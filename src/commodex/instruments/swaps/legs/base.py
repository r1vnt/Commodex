"""Evaluating one leg period: inputs, observations and the gross period amount.

A leg evaluates one period at a time and never sees the other legs. Netting
happens afterwards, in settlement, so every leg's gross amount stays available
for audit, disputes and settlement rules that differ by counterparty.

Amounts are signed relative to the leg's stated direction: a positive amount
is paid by the leg's payer to its receiver; a negative amount (a negative
price, a falling index) flows the other way. Only a ``RESOLVED`` amount is
final. A partial average gives a ``PROVISIONAL`` estimate that is never
payable as final, and a missing input leaves the amount ``UNRESOLVED`` with no
value; nothing is ever assumed.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from types import MappingProxyType
from typing import Any

from ....core.calendar import business_days as bd
from ....core.conventions.settlement.averaging import (
    AveragingMethod,
    AveragingObservation,
    calculate_settlement_average,
)
from ...base.parties import PartyRole
from ..enums import AmountStatus, FxConversionKind, LegKind, QuantityKind, RoundingPoint
from ..exceptions import InvalidSwapLegError, InvalidSwapTermsError
from ..identifiers import CurrencyCode, LegId, PeriodId
from ..pricing.averaging import day_weights
from ..pricing.rounding import round_at
from ..schedules.fixing_cache import fixing_schedule_cache
from ..schedules.periods import WEEKENDS_ONLY, calendar_identity

__all__ = [
    "LegInputs",
    "LegPeriodAmount",
    "Observation",
    "apply_price_features",
    "combine_status",
    "evaluate_leg",
    "evaluate_period",
    "expected_fixing_dates",
    "observe",
    "period_quantity",
    "volume_key",
]


_RANK = {AmountStatus.RESOLVED: 0, AmountStatus.PROVISIONAL: 1, AmountStatus.CONTINGENT: 2,
         AmountStatus.UNRESOLVED: 3}
_QUANTITY_WEIGHTED = {AveragingMethod.QUANTITY_WEIGHTED_MEAN: "quantity", AveragingMethod.VOLUME_WEIGHTED_MEAN: "volume",
                      AveragingMethod.DELIVERY_HOUR_WEIGHTED_MEAN: "delivery_hours"}


def _exact(value, name: str) -> Decimal:
    if isinstance(value, (bool, float)):
        raise InvalidSwapLegError(f"{name} must be exact (Decimal, int or str), not {type(value).__name__}")
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise InvalidSwapLegError(f"{name} is not a number: {value!r}") from exc
    if not result.is_finite():
        raise InvalidSwapLegError(f"{name} must be finite")
    return result


def _series(data: Mapping | None, name: str) -> Mapping[str, Mapping[date, Decimal]]:
    out = {}
    for key, values in (data or {}).items():
        out[str(key)] = MappingProxyType({d: _exact(v, f"{name}[{key}][{d}]") for d, v in values.items()})
    return MappingProxyType(out)


@dataclass(frozen=True, slots=True, kw_only=True)
class LegInputs:
    """Everything supplied to evaluate leg periods.

    ``fixings`` and ``weights`` map a benchmark id to dated values (weights
    feed volume- or quantity-weighted averages). ``volumes`` maps
    ``volume_key(production_key, start, end)`` to the quantity reported for
    that accrual period, so every leg on the same output reads one report. ``fx_rates`` maps ``"BASE/QUOTE"`` to dated
    rates. ``fixing_calendar`` decides which days are fixing days (weekdays
    when None) and ``payment_calendar`` counts FX fixing offsets.

    ``benchmark_calendars`` gives a benchmark its own publication calendar,
    used instead of ``fixing_calendar`` for that benchmark. ``common_pricing``
    lists the benchmarks that price only on days when all of them are
    published (set by the swap from its common pricing term, see
    :func:`..pricing.common_pricing.pricing_inputs`).
    """

    fixings: Mapping[str, Mapping[date, Decimal]] = field(default_factory=dict)
    weights: Mapping[str, Mapping[date, Decimal]] = field(default_factory=dict)
    volumes: Mapping[str, Decimal] = field(default_factory=dict)
    fx_rates: Mapping[str, Mapping[date, Decimal]] = field(default_factory=dict)
    fixing_calendar: Any = None
    payment_calendar: Any = None
    benchmark_calendars: Mapping[str, Any] = field(default_factory=dict)
    common_pricing: tuple[str, ...] = ()
    #: Per leg id, the price features applied to each period price in order (participation, then bounds);
    #: each has ``feature_id`` and ``apply(price) -> (price, hit)``. See :mod:`..features.application`.
    price_features: Mapping[str, tuple[Any, ...]] = field(default_factory=dict)
    #: Per (leg id, period id), the volume an accepted volume election gives the period.
    quantity_overrides: Mapping[tuple[str, str], Decimal] = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "fixings", _series(self.fixings, "fixings"))
        object.__setattr__(self, "weights", _series(self.weights, "weights"))
        object.__setattr__(self, "fx_rates", _series(self.fx_rates, "fx_rates"))
        volumes = {str(k): _exact(v, f"volumes[{k}]") for k, v in (self.volumes or {}).items()}
        if any(v < 0 for v in volumes.values()):
            raise InvalidSwapLegError("A reported volume is never negative")
        object.__setattr__(self, "volumes", MappingProxyType(volumes))
        object.__setattr__(self, "benchmark_calendars",
                           MappingProxyType({str(k): v for k, v in (self.benchmark_calendars or {}).items()}))
        object.__setattr__(self, "common_pricing", tuple(dict.fromkeys(str(b) for b in self.common_pricing)))
        object.__setattr__(self, "price_features", MappingProxyType(
            {str(k): tuple(v) for k, v in (self.price_features or {}).items()}))
        overrides = {(str(leg), str(period)): _exact(v, f"quantity_overrides[{leg}, {period}]")
                     for (leg, period), v in (self.quantity_overrides or {}).items()}
        if any(v < 0 for v in overrides.values()):
            raise InvalidSwapLegError("An elected volume is never negative")
        object.__setattr__(self, "quantity_overrides", MappingProxyType(overrides))
        if len(self.common_pricing) == 1:
            raise InvalidSwapLegError("Common pricing joins at least two benchmarks")

    def calendar_for(self, benchmark_id: str):
        """The calendar whose business days are ``benchmark_id``'s publication days."""
        return self.benchmark_calendars.get(str(benchmark_id), self.fixing_calendar)

    def fixing_days(self, benchmark_id: str, start: date, end: date) -> tuple[tuple[date, ...], str]:
        """``benchmark_id``'s fixing days in ``[start, end]`` and the name of the calendar that decided them."""
        benchmark_id = str(benchmark_id)
        common = self.common_pricing if benchmark_id in self.common_pricing else ()
        calendars = [self.calendar_for(b) for b in common] if common else [self.calendar_for(benchmark_id)]
        cache = fixing_schedule_cache()
        return cache.get_or_build(cache.key(benchmark_id, start, end, calendars, common),
                                  lambda: self._fixing_days(benchmark_id, start, end))

    def _fixing_days(self, benchmark_id: str, start: date, end: date) -> tuple[tuple[date, ...], str]:
        if benchmark_id in self.common_pricing:
            calendars = [self.calendar_for(b) for b in self.common_pricing]
            days = tuple(d for d in expected_fixing_dates(start, end, calendars[0])
                         if all(bd.is_business_day(d, c) for c in calendars[1:]))
            names = [calendar_identity(c) for c in calendars]
            name = names[0] if len(set(names)) == 1 else "common(" + "+".join(names) + ")"
            return days, name
        calendar = self.calendar_for(benchmark_id)
        return expected_fixing_dates(start, end, calendar), calendar_identity(calendar)

    def series(self, benchmark_id: str) -> Mapping[date, Decimal]:
        return self.fixings.get(str(benchmark_id), MappingProxyType({}))


@dataclass(frozen=True, slots=True, kw_only=True)
class Observation:
    """One benchmark observed for one period: which fixing days were expected, used and missing."""

    benchmark_id: str
    window_start: date
    window_end: date
    value: Decimal | None
    status: AmountStatus
    method: str  # "single_last", "single_first" or an averaging method
    expected: tuple[date, ...] = ()
    used: tuple[date, ...] = ()
    missing: tuple[date, ...] = ()
    fixing_calendar: str = WEEKENDS_ONLY  # which calendar decided the fixing days

    @property
    def requirement_keys(self) -> tuple[str, ...]:
        return tuple(f"fixing:{self.benchmark_id}@{d.isoformat()}" for d in self.missing)

    @property
    def fixed_fraction(self) -> Decimal:
        """The share of expected fixing days already fixed (by count)."""
        return Decimal(len(self.used)) / Decimal(len(self.expected)) if self.expected else Decimal(0)


@dataclass(frozen=True, slots=True, kw_only=True)
class LegPeriodAmount:
    """The gross amount of one leg for one period, with everything that produced it.

    ``amount`` is in the leg's payment currency, rounded once, and signed
    relative to the leg's payer and receiver. ``price_amount`` is the same
    amount before currency conversion and rounding, in ``price_currency``;
    ``unrounded_amount`` is it converted but not yet rounded, which a swap
    that rounds only the net amount uses.
    """

    leg_id: LegId
    period_id: PeriodId
    leg_kind: LegKind
    payer: PartyRole
    receiver: PartyRole
    payment_date: date
    currency: CurrencyCode
    amount: Decimal | None
    status: AmountStatus
    price: Decimal | None = None
    price_currency: CurrencyCode | None = None
    price_amount: Decimal | None = None
    quantity: Decimal | None = None
    quantity_unit: str | None = None
    fx_rate: Decimal | None = None
    unrounded_amount: Decimal | None = None  # the amount in the payment currency before its final rounding
    conversions: tuple[str, ...] = ()  # each conversion step applied, in order, with its factor
    observations: tuple[Observation, ...] = ()
    missing: tuple[str, ...] = ()
    components: Mapping[str, str] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "components", MappingProxyType(dict(self.components)))
        if not self.warnings and any(o.fixing_calendar == WEEKENDS_ONLY for o in self.observations):
            object.__setattr__(self, "warnings", (_WEEKDAYS_WARNING,))
        if (self.amount is None) != (self.status in (AmountStatus.UNRESOLVED, AmountStatus.CONTINGENT)):
            raise InvalidSwapLegError("An amount is present exactly when it is resolved or provisional")

    @property
    def final(self) -> bool:
        return self.status is AmountStatus.RESOLVED

    def signed_for(self, role: PartyRole | str) -> Decimal | None:
        """The amount from ``role``'s point of view: positive received, negative paid."""
        role = PartyRole(role)
        if self.amount is None:
            return None
        if role is self.receiver:
            return self.amount
        if role is self.payer:
            return -self.amount
        raise InvalidSwapLegError(f"{role.value} is not a party to leg {self.leg_id}")


def combine_status(statuses: Iterable[AmountStatus]) -> AmountStatus:
    """The least final of several statuses."""
    return max(statuses, key=_RANK.__getitem__, default=AmountStatus.RESOLVED)


_WEEKDAYS_WARNING = ("Fixing days were taken as weekdays: no fixing calendar was supplied, so a holiday counts as "
                     "a fixing day")


def expected_fixing_dates(start: date, end: date, calendar=None) -> tuple[date, ...]:
    """The fixing days in ``[start, end]``: business days of ``calendar`` (weekdays when None)."""
    days = (end - start).days + 1
    return tuple(d for d in (start + timedelta(days=i) for i in range(max(days, 0)))
                 if bd.is_business_day(d, calendar))


def observe(benchmark_id: str, start: date, end: date, inputs: LegInputs, *,
            averaging: AveragingMethod | None, single: str = "last", rounding=None) -> Observation:
    """Observe ``benchmark_id`` over ``[start, end]``.

    Without averaging the value is the fixing on the last (or, for a rate
    reset, the first) fixing day. With averaging every fixing day must have a
    fixing (and a weight, for a weighted average) for the result to be
    resolved; with some days missing the partial average is provisional, and
    with none it is unresolved. Fixings on days that are not fixing days are
    ignored. The fixing days are the benchmark's publication days, or the
    common pricing days when it is priced in common with others.

    ``rounding`` (the leg's :class:`~..types.LegRounding`) rounds each fixing
    and the average where the contract says; by default nothing is rounded.
    A time-weighted average weights each fixing by the calendar days it
    stands for.
    """
    expected, calendar_name = inputs.fixing_days(benchmark_id, start, end)
    series = inputs.series(benchmark_id)
    steps = rounding.steps if rounding is not None else ()
    stamp = {"fixing_calendar": calendar_name}
    if not expected:
        return Observation(**stamp, benchmark_id=benchmark_id, window_start=start, window_end=end, value=None,
                           status=AmountStatus.UNRESOLVED, method="none")
    if averaging is None:
        day = expected[-1] if single == "last" else expected[0]
        value = series.get(day)
        if value is not None:
            value = round_at(RoundingPoint.FIXING, value, steps)
        return Observation(**stamp, benchmark_id=benchmark_id, window_start=start, window_end=end, value=value,
                           status=AmountStatus.RESOLVED if value is not None else AmountStatus.UNRESOLVED,
                           method=f"single_{single}", expected=(day,), used=(day,) if value is not None else (),
                           missing=() if value is not None else (day,))
    method = AveragingMethod(averaging)
    weight_field = _QUANTITY_WEIGHTED.get(method)
    weights = inputs.weights.get(str(benchmark_id), {})
    if method is AveragingMethod.TIME_WEIGHTED_MEAN:
        weight_field, weights = "duration", day_weights(expected, end)
    used = [d for d in expected if d in series and (weight_field is None or d in weights)]
    missing = tuple(d for d in expected if d not in used)
    if not used:
        return Observation(**stamp, benchmark_id=benchmark_id, window_start=start, window_end=end, value=None,
                           status=AmountStatus.UNRESOLVED, method=method.value, expected=expected, missing=missing)
    observations = [AveragingObservation(price=round_at(RoundingPoint.FIXING, series[d], steps), observation_date=d,
                                         **({weight_field: weights[d]} if weight_field else {})) for d in used]
    result = calculate_settlement_average(method, observations)
    value = round_at(RoundingPoint.AVERAGE, result.price, steps)
    return Observation(**stamp, benchmark_id=benchmark_id, window_start=start, window_end=end, value=value,
                       status=AmountStatus.PROVISIONAL if missing else AmountStatus.RESOLVED,
                       method=method.value, expected=expected, used=tuple(used), missing=missing)


def volume_key(production_key: str, start: date, end: date) -> str:
    """The ``LegInputs.volumes`` key for output reported under ``production_key`` over ``[start, end]``."""
    return f"{production_key}@{start.isoformat()}/{end.isoformat()}"


def apply_price_features(leg, price: Decimal, inputs: LegInputs) -> tuple[Decimal, dict[str, Any]]:
    """``price`` after the leg's price features (participation, then bounds), and what each did.

    The result is rounded with the leg's price rounding; the components keep
    the price before the features and every feature that changed it.
    """
    features = inputs.price_features.get(str(leg.leg_id), ()) if inputs is not None else ()
    if not features:
        return price, {}
    adjusted, hits = price, []
    for feature in features:
        adjusted, hit = feature.apply(adjusted)
        if hit is not None:
            hits.append(f"{feature.feature_id}:{hit}")
    return leg.rounding.round_price(adjusted), {"price_before_features": price, "features_hit": ",".join(hits)}


def period_quantity(leg, period, inputs: LegInputs) -> tuple[Decimal | None, tuple[str, ...]]:
    """The period's quantity, and what is missing if it is not yet known.

    A production-linked period takes ``share`` of the volume reported for it.
    """
    if inputs is not None and (elected := inputs.quantity_overrides.get((str(leg.leg_id), str(period.period_id)))) \
            is not None:
        return elected, ()
    if period.quantity is not None:
        return period.quantity, ()
    rule = leg.quantity_rule
    if rule.kind is not QuantityKind.PRODUCTION_LINKED:
        raise InvalidSwapLegError(f"Period {period.period_id} has no quantity")
    key = volume_key(rule.production_key, period.accrual_start, period.accrual_end)
    reported = inputs.volumes.get(key)
    if reported is None:
        return None, (f"volume:{key}",)
    return reported * rule.share_for(period.accrual_start), ()


def _fx_rate(leg, period, fx, inputs: LegInputs) -> tuple[Decimal | None, tuple[str, ...]]:
    """Payment-currency units per one price-currency unit, or what is missing."""
    source, target = str(leg.price_rule.price_currency), str(leg.payment_currency)
    if fx is None or not fx.converts(source, target):
        raise InvalidSwapTermsError(f"Leg {leg.leg_id} prices in {source} and pays in {target}; "
                                    "pass the swap's conversion terms")
    if fx.kind is FxConversionKind.QUANTO_FIXED:
        rate = fx.fixed_rate
    else:
        day = (bd.add_business_days(period.payment_date, -fx.fixing_offset_days, inputs.payment_calendar)
               if fx.fixing_offset_days else period.payment_date)
        rate = inputs.fx_rates.get(f"{fx.base}/{fx.quote}", {}).get(day)
        if rate is None:
            return None, (f"fx:{fx.base}/{fx.quote}@{day.isoformat()}",)
        if rate <= 0:
            raise InvalidSwapLegError(f"FX rate {fx.base}/{fx.quote} on {day} must be positive")
    # ``rate`` is quote per one base
    return (rate, ()) if source == str(fx.base) else (Decimal(1) / rate, ())


def finish(leg, period, *, price: Decimal | None, quantity: Decimal | None, price_amount: Decimal | None,
           status: AmountStatus, inputs: LegInputs, fx=None, observations=(), missing=(),
           components: Mapping[str, Any] | None = None, fx_applied: bool = False) -> LegPeriodAmount:
    """Convert a period's price-currency amount to the payment currency and round it once.

    Conversions run in a fixed order and each is recorded: the price unit to
    the quantity unit (with a stated physical factor where needed), then the
    currency. ``fx_applied`` means the fixings were already converted day by
    day (:attr:`~..enums.FxApplication.DAILY_FIXING`), so no period rate is
    applied.
    """
    from ..pricing.conversion import price_unit_factor

    missing = list(missing)
    conversions: list[str] = []
    factor = price_unit_factor(leg)
    if factor is not None:
        conversions.append(factor.describe())
        if price_amount is not None:
            price_amount = factor.apply(price_amount)
    rate = None
    if leg.converted and not fx_applied:
        rate, fx_missing = _fx_rate(leg, period, fx, inputs)
        missing += fx_missing
        if rate is None:
            status = AmountStatus.UNRESOLVED
        else:
            conversions.append(f"currency {leg.price_rule.price_currency} -> {leg.payment_currency}: x {rate} "
                               "(period FX fixing)")
    elif fx_applied:
        conversions.append(f"currency {leg.price_rule.price_currency} -> {leg.payment_currency}: "
                           "each daily fixing at that day's FX rate")
    amount = unrounded = None
    if status not in (AmountStatus.UNRESOLVED, AmountStatus.CONTINGENT) and price_amount is not None:
        unrounded = price_amount * rate if rate is not None else price_amount
        amount = leg.rounding.round_amount(unrounded, leg.payment_currency)
    else:
        status = AmountStatus.UNRESOLVED if status is not AmountStatus.CONTINGENT else status
    details = {k: str(v) for k, v in (components or {}).items() if v is not None}
    return LegPeriodAmount(
        leg_id=leg.leg_id, period_id=period.period_id, leg_kind=leg.kind, payer=leg.payer, receiver=leg.receiver,
        payment_date=period.payment_date, currency=leg.payment_currency, amount=amount, status=status, price=price,
        price_currency=leg.price_rule.price_currency, price_amount=price_amount, quantity=quantity,
        quantity_unit=period.quantity_unit, fx_rate=rate, unrounded_amount=unrounded, conversions=tuple(conversions),
        observations=tuple(observations), missing=tuple(missing), components=details)


def evaluate_period(leg, period, inputs: LegInputs | None = None, *, fx=None) -> LegPeriodAmount:
    """The gross amount of ``leg`` for one of its own ``period``s.

    ``fx`` is the swap's conversion terms for this leg's currencies, needed
    only when the leg prices in one currency and pays in another.
    """
    if period.leg_id != leg.leg_id:
        raise InvalidSwapLegError(f"Period {period.period_id} belongs to leg {period.leg_id}, not {leg.leg_id}")
    inputs = inputs or LegInputs()
    from . import financing, fixed, floating, formula, total_return

    evaluator = {LegKind.FIXED: fixed.evaluate_fixed, LegKind.FLOATING: floating.evaluate_floating,
                 LegKind.FORMULA: formula.evaluate_formula, LegKind.TOTAL_RETURN: total_return.evaluate_total_return,
                 LegKind.FINANCING: financing.evaluate_financing}[leg.kind]
    amount = evaluator(leg, period, inputs, fx=fx)
    built_on = getattr(period, "fixing_calendar", None)
    used = calendar_identity(inputs.fixing_calendar)
    if amount.observations and built_on is not None and built_on != used:
        amount = replace(amount, warnings=(*amount.warnings, (
            f"Period {period.period_id} was scheduled on fixing calendar {built_on} but evaluated on {used}; "
            "its scheduled fixing dates may differ from those used")))
    return amount


def evaluate_leg(leg, periods, inputs: LegInputs | None = None, *, fx=None) -> tuple[LegPeriodAmount, ...]:
    """Every given period of one leg, each evaluated on its own."""
    return tuple(evaluate_period(leg, p, inputs, fx=fx) for p in periods)
