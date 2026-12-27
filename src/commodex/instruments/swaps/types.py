"""The parts every swap leg is built from: its price rule, quantity rule, schedule and rounding.

Each leg carries its own of each, so a monthly floating leg and a quarterly
fixed leg, or a fixed leg with a step-up volume, need no workaround. The rules
here are declarative; the ``legs/``, ``pricing/``, ``quantities/`` and
``schedules/`` packages add constructors and evaluation on top of them.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from ...core.calendar.enums import BusinessDayConvention
from ...core.conventions.settlement.averaging import AveragingMethod
from ..cashflows.schedules.accrual_periods import (
    AccrualPeriodEntry,
    generate_accrual_periods,
)
from ..cashflows.schedules.frequencies import FrequencySpec, ScheduleFrequency
from ..cashflows.schedules.payment_lags import PaymentLag, apply_payment_lag
from ..cashflows.schedules.stubs import StubRule
from .enums import (
    LegKind,
    PriceDetermination,
    QuantityKind,
    RateBasis,
    ReferenceType,
    RoundingPoint,
)
from .exceptions import (
    InvalidSwapPriceRuleError,
    InvalidSwapQuantityError,
    InvalidSwapScheduleError,
)
from .identifiers import CurrencyCode
from .pricing.lagged import add_months
from .pricing.lagged import lagged_window as _lagged
from .quantities.rates import EligibleHours, QuantityResolution, count_days, count_hours
from .references import BenchmarkReference, CalendarReference
from .schedules.payment import NoticeRule
from .schedules.periods import DayBoundary, SeasonCycle

__all__ = [
    "AveragingMethod",
    "LegPriceRule",
    "LegQuantityRule",
    "LegRounding",
    "LegSchedule",
    "ScheduledVolume",
    "currency_minor_digits",
    "lagged_window",
]

_WEIGHTED = frozenset({AveragingMethod.QUANTITY_WEIGHTED_MEAN, AveragingMethod.VOLUME_WEIGHTED_MEAN,
                       AveragingMethod.TIME_WEIGHTED_MEAN, AveragingMethod.DELIVERY_HOUR_WEIGHTED_MEAN})


def _decimal(value, name: str, error=InvalidSwapPriceRuleError) -> Decimal:
    if isinstance(value, (bool, float)):
        raise error(f"{name} must be exact (Decimal, int or str), not {type(value).__name__}")
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise error(f"{name} is not a number: {value!r}") from exc
    if not result.is_finite():
        raise error(f"{name} must be finite")
    return result


def _int(value, name: str, error, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise error(f"{name} must be an int >= {minimum} (got {value!r})")
    return value


# ---------------------------------------------------------------------------------------- price


@dataclass(frozen=True, slots=True, kw_only=True)
class LegPriceRule:
    """How one leg's price (or rate) is set each period.

    ======================  ====================================================================
    ``FIXED``               ``fixed_price``, or a ``fixed_schedule`` (per-period, stepped or
                            escalating prices, from :mod:`.legs.fixed`)
    ``FLOATING``            ``benchmarks`` with ``weights``, an optional ``averaging`` method and
                            ``lag_months``; price = multiplier x weighted value + differential
    ``FORMULA``             a ``formula`` (:mod:`.legs.formula`): several references, each with its
                            own weight, conversion and lag; its benchmarks are taken from it
    ``TOTAL_RETURN``        one index benchmark and the agreed ``initial_level``; the leg pays the
                            change in level each period
    ``FINANCING``           a fixed rate (``fixed_price`` or ``fixed_schedule``), or one rate benchmark
                            plus ``differential``, accrued with ``day_count_convention``
    ======================  ====================================================================

    ``reference_type`` is inferred when not stated: one benchmark is a single
    benchmark; several with mixed signs are a spread; several positive weights a
    basket. An index must be stated. ``price_currency`` is the currency the
    price is quoted in; the leg's payment currency may differ, in which case the
    swap's settlement terms must say how it is converted.
    """

    kind: LegKind
    price_currency: CurrencyCode
    price_unit: str | None = None  # e.g. "USD/bbl" (a bare "bbl" means per bbl in the price currency); None for rates
    fixed_price: Decimal | None = None
    fixed_schedule: Any = None  # a legs.fixed.FixedPriceSchedule
    benchmarks: tuple[BenchmarkReference, ...] = ()
    weights: tuple[Decimal, ...] = ()
    reference_type: ReferenceType | None = None
    averaging: AveragingMethod | None = None  # None: a single fixing per period
    lag_months: int = 0  # the fixing window starts this many months before the period
    window_months: int | None = None  # a lagged average: whole months ending lag_months before the period
    hold_months: int | None = None  # a lagged average's price holds for this many months (6-1-3: 3)
    hold_anchor_month: int = 1  # hold blocks are aligned to this calendar month
    differential: Decimal = Decimal(0)
    multiplier: Decimal = Decimal(1)
    formula: Any = None  # a legs.formula.FormulaDefinition
    initial_level: Decimal | None = None  # total return: the agreed starting index level
    day_count_convention: str | None = None  # financing legs only
    fixing_day: str | None = None  # single fixing: "last" or "first" day of the window (default by kind)
    compounding: bool = False  # financing on a rate benchmark: compound daily in arrears
    conversion_factors: tuple[Any, ...] = ()  # PhysicalFactor records for price-unit to quantity-unit conversion

    def __post_init__(self):
        object.__setattr__(self, "kind", LegKind(self.kind))
        object.__setattr__(self, "price_currency", CurrencyCode(self.price_currency))
        for name in ("fixed_price", "initial_level"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, _decimal(getattr(self, name), name))
        object.__setattr__(self, "differential", _decimal(self.differential, "differential"))
        object.__setattr__(self, "multiplier", _decimal(self.multiplier, "multiplier"))
        if self.multiplier == 0:
            raise InvalidSwapPriceRuleError("A zero multiplier makes the leg pay nothing")
        if self.fixed_schedule is not None and not callable(getattr(self.fixed_schedule, "price_for", None)):
            raise InvalidSwapPriceRuleError("fixed_schedule must be a FixedPriceSchedule")
        if self.formula is not None:
            if not hasattr(self.formula, "components") or not hasattr(self.formula, "formula_id"):
                raise InvalidSwapPriceRuleError("formula must be a FormulaDefinition")
            if self.benchmarks or self.weights:
                raise InvalidSwapPriceRuleError("A formula's benchmarks and weights come from its components")
            object.__setattr__(self, "benchmarks", tuple(dict.fromkeys(c.benchmark for c in self.formula.components)))
        object.__setattr__(self, "benchmarks", tuple(self.benchmarks))
        if not all(isinstance(b, BenchmarkReference) for b in self.benchmarks):
            raise InvalidSwapPriceRuleError("benchmarks must be BenchmarkReference records")
        if self.formula is None and len({b.benchmark_id for b in self.benchmarks}) != len(self.benchmarks):
            raise InvalidSwapPriceRuleError("A benchmark appears twice in one price rule")
        if self.formula is not None:
            weights = tuple(Decimal(1) for _ in self.benchmarks)
        else:
            weights = tuple(_decimal(w, "weight") for w in self.weights) or tuple(Decimal(1) for _ in self.benchmarks)
        if len(weights) != len(self.benchmarks):
            raise InvalidSwapPriceRuleError("Give one weight per benchmark")
        if any(w == 0 for w in weights):
            raise InvalidSwapPriceRuleError("A zero weight: leave the benchmark out instead")
        object.__setattr__(self, "weights", weights)
        if self.averaging is not None:
            object.__setattr__(self, "averaging", AveragingMethod(self.averaging))
        _int(self.lag_months, "lag_months", InvalidSwapPriceRuleError)
        if self.window_months is not None:
            _int(self.window_months, "window_months", InvalidSwapPriceRuleError, minimum=1)
        if self.hold_months is not None:
            _int(self.hold_months, "hold_months", InvalidSwapPriceRuleError, minimum=1)
            if self.window_months is None:
                raise InvalidSwapPriceRuleError("A hold period applies to a lagged average; state window_months")
        _int(self.hold_anchor_month, "hold_anchor_month", InvalidSwapPriceRuleError, minimum=1)
        if self.hold_anchor_month > 12:
            raise InvalidSwapPriceRuleError("hold_anchor_month is a month number, 1 to 12")
        from ..base.support.physical import PhysicalFactor

        object.__setattr__(self, "conversion_factors", tuple(self.conversion_factors))
        if not all(isinstance(f, PhysicalFactor) for f in self.conversion_factors):
            raise InvalidSwapPriceRuleError("conversion_factors holds PhysicalFactor records")
        if self.price_unit is not None and (not isinstance(self.price_unit, str) or not self.price_unit.strip()):
            raise InvalidSwapPriceRuleError("price_unit must be a non-empty string")
        if self.price_unit is not None and "/" not in self.price_unit:
            # a bare unit ("bbl") is a price per that unit in the price currency
            object.__setattr__(self, "price_unit", f"{self.price_currency}/{self.price_unit.strip()}")
        self._check_kind()
        object.__setattr__(self, "reference_type", self._reference_type())

    def _check_kind(self) -> None:
        kind = self.kind
        observes = bool(self.benchmarks)
        fixed_given = (self.fixed_price is not None) + (self.fixed_schedule is not None)
        if fixed_given > 1:
            raise InvalidSwapPriceRuleError("State fixed_price or fixed_schedule, not both")
        if kind is LegKind.FIXED:
            if not fixed_given or observes:
                raise InvalidSwapPriceRuleError("A fixed leg states a fixed price (or schedule) and no benchmark")
        elif kind is LegKind.FLOATING:
            if not observes or fixed_given:
                raise InvalidSwapPriceRuleError("A floating leg states at least one benchmark and no fixed price")
        elif kind is LegKind.FORMULA:
            if self.formula is None:
                raise InvalidSwapPriceRuleError("A formula leg states its formula")
            if self.averaging is not None or self.lag_months or self.window_months or self.hold_months:
                raise InvalidSwapPriceRuleError("A formula states averaging and lags on each component")
        elif kind is LegKind.TOTAL_RETURN:
            if len(self.benchmarks) != 1 or self.initial_level is None:
                raise InvalidSwapPriceRuleError("A total-return leg follows exactly one index from an agreed "
                                                "initial_level")
            if self.initial_level <= 0:
                raise InvalidSwapPriceRuleError("initial_level must be positive")
            if self.averaging is not None or self.lag_months:
                raise InvalidSwapPriceRuleError("A total-return leg observes the index level at each period end")
            if self.differential:
                raise InvalidSwapPriceRuleError("A total-return leg pays the index change; put a spread on the "
                                                "financing leg")
        elif kind is LegKind.FINANCING:
            if bool(fixed_given) == bool(self.benchmarks) or len(self.benchmarks) > 1:
                raise InvalidSwapPriceRuleError("A financing leg has a fixed rate or exactly one rate benchmark")
            if not self.day_count_convention:
                raise InvalidSwapPriceRuleError("A financing leg states its day-count convention")
        if kind is not LegKind.FINANCING and self.day_count_convention is not None:
            raise InvalidSwapPriceRuleError("Only a financing leg accrues with a day-count convention")
        if kind is not LegKind.FORMULA and self.formula is not None:
            raise InvalidSwapPriceRuleError("Only a formula leg states a formula")
        if kind is not LegKind.TOTAL_RETURN and self.initial_level is not None:
            raise InvalidSwapPriceRuleError("Only a total-return leg states an initial level")
        if self.fixing_day is not None:
            if self.fixing_day not in ("last", "first"):
                raise InvalidSwapPriceRuleError('fixing_day is "last" or "first"')
            if not observes or self.averaging is not None or self.formula is not None:
                raise InvalidSwapPriceRuleError("fixing_day applies to a single fixing of a benchmark")
        if not isinstance(self.compounding, bool):
            raise InvalidSwapPriceRuleError("compounding must be a bool")
        if self.compounding and (kind is not LegKind.FINANCING or not observes or self.averaging is not None):
            raise InvalidSwapPriceRuleError("Compounding in arrears applies to a financing leg on a rate benchmark, "
                                            "without averaging")
        if not observes and (self.averaging is not None or self.lag_months or self.window_months):
            raise InvalidSwapPriceRuleError("Averaging and lags apply only to observed benchmarks")
        if self.window_months is not None and self.averaging is None:
            raise InvalidSwapPriceRuleError("A lagged window is averaged; state the averaging method")

    def _reference_type(self) -> ReferenceType:
        stated = None if self.reference_type is None else ReferenceType(self.reference_type)
        if not self.benchmarks:
            if stated not in (None, ReferenceType.NONE):
                raise InvalidSwapPriceRuleError("A rule with no benchmark refers to nothing")
            return ReferenceType.NONE
        if self.kind is LegKind.TOTAL_RETURN:
            if stated not in (None, ReferenceType.INDEX):
                raise InvalidSwapPriceRuleError("A total-return leg refers to an index")
            return ReferenceType.INDEX
        if stated is ReferenceType.NONE:
            raise InvalidSwapPriceRuleError("A rule with benchmarks refers to something")
        weights = ([c.weight for c in self.formula.components] if self.formula is not None else self.weights)
        signs = {w > 0 for w in weights}
        inferred = (ReferenceType.SINGLE_BENCHMARK if len(self.benchmarks) == 1
                    else ReferenceType.SPREAD if len(signs) == 2 else ReferenceType.BASKET)
        if stated is None or stated is ReferenceType.INDEX:
            return stated or inferred
        if stated is not inferred:
            raise InvalidSwapPriceRuleError(f"The benchmarks and weights describe a {inferred.value}, "
                                            f"not a {stated.value}")
        return stated

    @property
    def observed(self) -> bool:
        """True if the price needs fixings."""
        return bool(self.benchmarks)

    @property
    def single_fixing_day(self) -> str:
        """Which day of the window a single fixing is taken on: a rate resets on the first, a price
        settles on the last, unless the contract says otherwise."""
        return self.fixing_day or ("first" if self.kind is LegKind.FINANCING else "last")

    @property
    def formula_id(self) -> str | None:
        return None if self.formula is None else self.formula.formula_id

    def _methods(self) -> list[tuple[AveragingMethod | None, int]]:
        if self.formula is not None:
            return [(c.averaging, c.lag_months or c.window_months) for c in self.formula.components]
        return [(self.averaging, self.lag_months or self.window_months)]

    @property
    def determination(self) -> PriceDetermination:
        if not self.observed:
            return PriceDetermination.NONE
        methods = self._methods()
        if any(m is not None and lag for m, lag in methods):
            return PriceDetermination.LAGGED_AVERAGE
        if any(m in _WEIGHTED for m, _ in methods):
            return PriceDetermination.WEIGHTED_AVERAGE
        if any(m is not None for m, _ in methods) or self.compounding:
            return PriceDetermination.AVERAGE
        return PriceDetermination.SINGLE_FIXING

    def benchmark_windows(self, accrual_start: date, accrual_end: date) -> tuple[tuple[BenchmarkReference, date, date], ...]:
        """Each benchmark with the window of dates whose fixings it needs for this period."""
        if self.formula is not None:
            return tuple((c.benchmark, *c.window(accrual_start, accrual_end)) for c in self.formula.components)
        window = lagged_window(accrual_start, accrual_end, self.lag_months, self.window_months, self.hold_months,
                               self.hold_anchor_month)
        return tuple((b, *window) for b in self.benchmarks)

    def fixing_window(self, accrual_start: date, accrual_end: date) -> tuple[date, date]:
        """The span of dates whose fixings set this period's price (the period itself unless lagged)."""
        windows = self.benchmark_windows(accrual_start, accrual_end)
        if not windows:
            return accrual_start, accrual_end
        return min(w[1] for w in windows), max(w[2] for w in windows)


def lagged_window(accrual_start: date, accrual_end: date, lag_months: int, window_months: int | None,
                  hold_months: int | None = None, anchor_month: int = 1) -> tuple[date, date]:
    """The fixing window of a period; see :func:`.pricing.lagged.lagged_window`."""
    return _lagged(accrual_start, accrual_end, lag_months, window_months, hold_months, anchor_month)


def _add_months(day: date, months: int) -> date:
    return add_months(day, months)


# ---------------------------------------------------------------------------------------- quantity


@dataclass(frozen=True, slots=True, kw_only=True)
class ScheduledVolume:
    """The volume of the period that starts on ``period_start``: a ``quantity``, a ``rate`` or a ``share``.

    A rate (per day or per hour, by the rule's ``rate_basis``) is resolved
    against the period's own count, so seasonal daily rates still give the
    right total in a leap year. A share is the fraction of reported
    production a production-linked leg settles in that period.
    """

    period_start: date
    quantity: Decimal | None = None
    rate: Decimal | None = None
    share: Decimal | None = None

    def __post_init__(self):
        if type(self.period_start) is not date:
            raise InvalidSwapQuantityError("period_start must be a date")
        if sum(v is not None for v in (self.quantity, self.rate, self.share)) != 1:
            raise InvalidSwapQuantityError(f"The volume for {self.period_start} is a quantity, a rate or a share")
        if self.share is not None:
            object.__setattr__(self, "share", _decimal(self.share, "share", InvalidSwapQuantityError))
            if not Decimal(0) < self.share <= 1:
                raise InvalidSwapQuantityError("A share is a fraction of production in (0, 1]")
        for name in ("quantity", "rate"):
            value = getattr(self, name)
            if value is not None:
                value = _decimal(value, name, InvalidSwapQuantityError)
                if value < 0:
                    raise InvalidSwapQuantityError(
                        "A scheduled volume is never negative; direction comes from the roles")
                object.__setattr__(self, name, value)


@dataclass(frozen=True, slots=True, kw_only=True)
class LegQuantityRule:
    """How much one leg's price applies to in each period.

    ======================  ====================================================================
    ``CONSTANT``            ``quantity`` every period
    ``SCHEDULED``           one ``ScheduledVolume`` per period (a quantity, or a rate with
                            ``rate_basis``), keyed by the period's start: step, seasonal,
                            amortising or accreting volumes
    ``RATE_BASED``          ``rate`` x the period's calendar days, business days or hours
                            (``rate_basis``); ``eligible_hours`` narrows the hours
    ``PRODUCTION_LINKED``   ``share`` of supplied production (``production_key``), or a share per
                            period in ``schedule``; unknown until reported, and never assumed
    ``NOTIONAL``            a money amount in ``unit`` (a currency), constant or scheduled, for
                            return and financing legs; it has no physical quantity
    ======================  ====================================================================

    Quantities are never negative: which party pays comes from the leg's roles.
    Each leg has its own rule and unit, so a processing swap's legs can settle
    barrels against gallons. The rate and each period's resolved total are
    kept apart (see ``quantities/rates.py``).
    """

    kind: QuantityKind
    unit: str
    quantity: Decimal | None = None
    schedule: tuple[ScheduledVolume, ...] = ()
    rate: Decimal | None = None
    rate_basis: RateBasis | None = None
    production_key: str | None = None
    share: Decimal = Decimal(1)
    eligible_hours: EligibleHours | None = None

    def __post_init__(self):
        object.__setattr__(self, "kind", QuantityKind(self.kind))
        if not isinstance(self.unit, str) or not self.unit.strip():
            raise InvalidSwapQuantityError("A quantity rule states its unit")
        for name in ("quantity", "rate"):
            value = getattr(self, name)
            if value is not None:
                value = _decimal(value, name, InvalidSwapQuantityError)
                if value < 0:
                    raise InvalidSwapQuantityError(f"{name} is never negative; direction comes from the roles")
                object.__setattr__(self, name, value)
        object.__setattr__(self, "share", _decimal(self.share, "share", InvalidSwapQuantityError))
        if not Decimal(0) < self.share <= 1:
            raise InvalidSwapQuantityError("share is a fraction of production in (0, 1]")
        object.__setattr__(self, "schedule", tuple(sorted(self.schedule, key=lambda v: v.period_start)))
        if not all(isinstance(v, ScheduledVolume) for v in self.schedule):
            raise InvalidSwapQuantityError("schedule holds ScheduledVolume records")
        if len({v.period_start for v in self.schedule}) != len(self.schedule):
            raise InvalidSwapQuantityError("Two scheduled quantities for one period")
        if self.rate_basis is not None:
            object.__setattr__(self, "rate_basis", RateBasis(self.rate_basis))
        if self.eligible_hours is not None:
            if not isinstance(self.eligible_hours, EligibleHours):
                raise InvalidSwapQuantityError("eligible_hours must be EligibleHours")
            if self.rate_basis is not RateBasis.HOURS:
                raise InvalidSwapQuantityError("Eligible hours only narrow a rate per hour")
        self._check_kind()

    def _check_kind(self) -> None:
        kind = self.kind
        scheduled_rates = any(v.rate is not None for v in self.schedule)
        scheduled_shares = any(v.share is not None for v in self.schedule)
        if scheduled_shares != (kind is QuantityKind.PRODUCTION_LINKED and bool(self.schedule)) \
                or (scheduled_shares and not all(v.share is not None for v in self.schedule)):
            raise InvalidSwapQuantityError("Scheduled shares belong to a production-linked rule, and only shares do")
        given = {"quantity": self.quantity is not None, "schedule": bool(self.schedule),
                 "rate": self.rate is not None,
                 "rate_basis": self.rate_basis is not None,
                 "production": self.production_key is not None or self.share != 1}
        allowed = {QuantityKind.CONSTANT: {"quantity"},
                   QuantityKind.SCHEDULED: {"schedule", "rate_basis"} if scheduled_rates else {"schedule"},
                   QuantityKind.RATE_BASED: {"rate", "rate_basis"},
                   QuantityKind.PRODUCTION_LINKED: {"production", "schedule"},
                   QuantityKind.NOTIONAL: {"quantity", "schedule"}}[kind]
        extra = [name for name, present in given.items() if present and name not in allowed]
        if extra:
            raise InvalidSwapQuantityError(f"A {kind.value} quantity does not use {', '.join(extra)}")
        if kind is QuantityKind.CONSTANT and self.quantity is None:
            raise InvalidSwapQuantityError("A constant quantity states quantity")
        if kind is QuantityKind.SCHEDULED:
            if not self.schedule:
                raise InvalidSwapQuantityError("A scheduled quantity states one volume per period")
            if scheduled_rates and self.rate_basis is None:
                raise InvalidSwapQuantityError("Scheduled rates state what they multiply (rate_basis)")
        if kind is QuantityKind.RATE_BASED and (self.rate is None or self.rate_basis is None):
            raise InvalidSwapQuantityError("A rate-based quantity states rate and rate_basis")
        if kind is QuantityKind.PRODUCTION_LINKED and not self.production_key:
            raise InvalidSwapQuantityError("A production-linked quantity names its production_key")
        if kind is QuantityKind.NOTIONAL:
            if (self.quantity is None) == (not self.schedule):
                raise InvalidSwapQuantityError("A notional is one amount or a schedule of amounts")
            if scheduled_rates:
                raise InvalidSwapQuantityError("A notional schedule holds amounts, not rates")
            from ...core.units.currencies import CURRENCY_CATALOG

            try:
                CURRENCY_CATALOG.resolve(self.unit)
            except Exception as exc:  # the catalogue raises its own lookup errors
                raise InvalidSwapQuantityError(f"A notional is stated in a currency, not {self.unit}") from exc

    @property
    def known_in_advance(self) -> bool:
        return self.kind is not QuantityKind.PRODUCTION_LINKED

    def share_for(self, period_start: date) -> Decimal:
        """The share of production settled in the period starting ``period_start``."""
        for volume in self.schedule:
            if volume.period_start == period_start and volume.share is not None:
                return volume.share
        if self.schedule:
            raise InvalidSwapQuantityError(f"No scheduled share for the period starting {period_start}")
        return self.share

    @property
    def monetary(self) -> bool:
        """True for a money notional, which has no physical quantity."""
        return self.kind is QuantityKind.NOTIONAL

    def resolve(self, period_start: date, period_end: date, *, calendar=None, boundary=None) -> QuantityResolution:
        """The quantity of the period ``[period_start, period_end]`` (both inclusive), with its rate and count.

        A production-linked period has no total until production is reported.
        A scheduled quantity with no entry for the period raises rather than
        defaulting to zero.
        """
        base = {"unit": self.unit, "notional": self.monetary}
        if self.kind in (QuantityKind.CONSTANT, QuantityKind.NOTIONAL) and self.quantity is not None:
            return QuantityResolution(total=self.quantity, **base)
        if self.kind is QuantityKind.PRODUCTION_LINKED:
            return QuantityResolution(total=None, missing=(f"production:{self.production_key}",), **base)
        if self.kind is QuantityKind.RATE_BASED:
            return self._rated(self.rate, period_start, period_end, calendar, boundary, base)
        for volume in self.schedule:
            if volume.period_start == period_start:
                if volume.rate is not None:
                    return self._rated(volume.rate, period_start, period_end, calendar, boundary, base)
                return QuantityResolution(total=volume.quantity, **base)
        raise InvalidSwapQuantityError(f"No scheduled quantity for the period starting {period_start}")

    def _rated(self, rate, start, end, calendar, boundary, base) -> QuantityResolution:
        if self.rate_basis is RateBasis.HOURS:
            count = count_hours(boundary, start, end, self.eligible_hours, calendar)
        else:
            count = Decimal(count_days(self.rate_basis, start, end, calendar))
        return QuantityResolution(total=rate * count, rate=rate, basis=self.rate_basis, count=count, **base)

    def quantity_for(self, period_start: date, period_end: date, *, calendar=None, boundary=None) -> Decimal | None:
        """The period's resolved total (None until production is reported)."""
        return self.resolve(period_start, period_end, calendar=calendar, boundary=boundary).total

    def check_periods(self, period_starts: Iterable[date]) -> None:
        """A schedule covers exactly the leg's periods: none missing, none extra."""
        if not self.schedule:
            return
        starts = set(period_starts)
        scheduled = {v.period_start for v in self.schedule}
        missing, extra = sorted(starts - scheduled), sorted(scheduled - starts)
        if missing or extra:
            raise InvalidSwapQuantityError(
                "The volume schedule does not match the leg's periods"
                + (f"; missing {', '.join(map(str, missing))}" if missing else "")
                + (f"; not a period start: {', '.join(map(str, extra))}" if extra else ""))


# ---------------------------------------------------------------------------------------- schedule


@dataclass(frozen=True, slots=True, kw_only=True)
class LegSchedule:
    """One leg's calculation periods and payment dates.

    ``frequency`` is a shared-engine frequency (daily to annual, once, or custom
    dates through ``FrequencySpec``) or a :class:`SeasonCycle`. Commodity swap
    periods are usually whole calendar months, so calculation dates default to
    unadjusted; payment adjustment never moves them. Payment dates follow
    ``payment_lag`` after each period's last day (or first day, if paid in
    advance) on ``calendar_reference``'s business days. The lag must be
    stated: confirmations differ and no default is safe.

    ``first_regular_start`` / ``last_regular_end`` name where the regular
    periods begin and end, making anything outside them a stub.
    ``day_boundary`` sets when delivery days start (gas days, power hours).
    ``notice`` places an invoice or notice date where the agreement needs one.
    See ``swaps/schedules``.
    """

    frequency: FrequencySpec | ScheduleFrequency | SeasonCycle
    payment_lag: PaymentLag  # stated per leg: there is no market-wide default
    stub_rule: StubRule = StubRule.SHORT_FRONT
    accrual_adjustment: BusinessDayConvention = BusinessDayConvention.UNADJUSTED
    calendar_reference: CalendarReference | None = None
    in_advance: bool = False
    first_regular_start: date | None = None
    last_regular_end: date | None = None
    day_boundary: DayBoundary | None = None
    notice: NoticeRule | None = None

    def __post_init__(self):
        frequency = self.frequency
        if isinstance(frequency, (str, ScheduleFrequency)):
            frequency = FrequencySpec(frequency=ScheduleFrequency(frequency))
        if not isinstance(frequency, (FrequencySpec, SeasonCycle)):
            raise InvalidSwapScheduleError("frequency must be a FrequencySpec, ScheduleFrequency or SeasonCycle")
        for name in ("first_regular_start", "last_regular_end"):
            value = getattr(self, name)
            if value is not None and type(value) is not date:
                raise InvalidSwapScheduleError(f"{name} must be a date")
        if self.day_boundary is not None and not isinstance(self.day_boundary, DayBoundary):
            raise InvalidSwapScheduleError("day_boundary must be a DayBoundary")
        if self.notice is not None and not isinstance(self.notice, NoticeRule):
            raise InvalidSwapScheduleError("notice must be a NoticeRule")
        object.__setattr__(self, "frequency", frequency)
        if not isinstance(self.payment_lag, PaymentLag):
            raise InvalidSwapScheduleError("payment_lag must be a PaymentLag")
        object.__setattr__(self, "stub_rule", StubRule(self.stub_rule))
        object.__setattr__(self, "accrual_adjustment", BusinessDayConvention(self.accrual_adjustment))
        if self.calendar_reference is not None and not isinstance(self.calendar_reference, CalendarReference):
            raise InvalidSwapScheduleError("calendar_reference must be a CalendarReference")
        if not isinstance(self.in_advance, bool):
            raise InvalidSwapScheduleError("in_advance must be a bool")

    @property
    def frequency_name(self) -> str:
        if isinstance(self.frequency, SeasonCycle):
            return self.frequency.frequency_name
        return self.frequency.frequency.value

    def periods(self, effective: date, termination: date, *, calendar=None, fixing_calendar=None,
                pricing_window=None, determination=None, day_count_convention: str | None = None):
        """The leg's :class:`~.schedules.periods.SchedulePeriod` records from ``effective`` to
        ``termination`` (both inclusive); see :func:`~.schedules.generation.generate_schedule`."""
        from .schedules.generation import generate_schedule

        try:
            return generate_schedule(self, effective, termination, calendar=calendar,
                                     fixing_calendar=fixing_calendar, pricing_window=pricing_window,
                                     determination=determination, day_count_convention=day_count_convention)
        except InvalidSwapScheduleError:
            raise
        except (ValueError, TypeError) as exc:
            raise InvalidSwapScheduleError(f"The schedule cannot be generated: {exc}") from exc

    def payment_date(self, start: date, end: date, *, calendar=None) -> date:
        """The payment date of the period ``[start, end]`` (inclusive): ``payment_lag`` after its last
        day, or after its first day when paid in advance."""
        _, adjusted = apply_payment_lag(start if self.in_advance else end, self.payment_lag, calendar=calendar)
        return adjusted

    def accrual_periods(self, effective: date, termination: date, *, calendar=None,
                        day_count_convention: str = "ACT/360") -> tuple[AccrualPeriodEntry, ...]:
        """The leg's periods from ``effective`` to ``termination``, from the shared schedule engine.

        Accrual ends are exclusive in the engine; :class:`~.base.SwapLeg`
        turns them into inclusive period ends.
        """
        if termination <= effective:
            raise InvalidSwapScheduleError("A schedule ends after it starts")
        if isinstance(self.frequency, SeasonCycle):
            raise InvalidSwapScheduleError("The shared engine has no seasons; use periods()")
        from ..cashflows.schedules.base import PaymentConventionKind

        try:
            return generate_accrual_periods(
                effective, termination, frequency=self.frequency, day_count_convention=day_count_convention,
                stub_rule=self.stub_rule, accrual_adjustment=self.accrual_adjustment,
                payment_convention=PaymentConventionKind.IN_ADVANCE if self.in_advance
                else PaymentConventionKind.IN_ARREARS,
                payment_lag=self.payment_lag, calendar=calendar)
        except (ValueError, TypeError) as exc:
            raise InvalidSwapScheduleError(f"The schedule cannot be generated: {exc}") from exc


# ---------------------------------------------------------------------------------------- rounding

_MODES = {"half_up": ROUND_HALF_UP, "half_even": ROUND_HALF_EVEN}


@dataclass(frozen=True, slots=True, kw_only=True)
class LegRounding:
    """How a leg rounds its period price and amount.

    Rounding points, in calculation order: ``fixing_places`` (each fixing),
    ``average_places`` (the period average), ``price_places`` (the leg's
    converted price, after multiplier and differential) and ``amount_places``
    (the period amount). None means no rounding there, and by default nothing
    is rounded before the leg amount. ``amount_places`` None rounds the
    amount to the payment currency's minor units from the shared currency
    catalogue (2 for USD, 0 for JPY, 3 for KWD); state it to override. Net
    rounding is a swap term (``SwapSettlementTerms.net_rounding``).
    """

    price_places: int | None = None
    amount_places: int | None = None
    mode: str = "half_up"
    fixing_places: int | None = None
    average_places: int | None = None

    @property
    def steps(self) -> tuple:
        """The roundings before the leg amount, as :class:`~.pricing.rounding.RoundingStep` records."""
        from .pricing.rounding import RoundingStep

        points = ((RoundingPoint.FIXING, self.fixing_places), (RoundingPoint.AVERAGE, self.average_places),
                  (RoundingPoint.CONVERTED_PRICE, self.price_places))
        return tuple(RoundingStep(point=p, places=n, mode=self.mode) for p, n in points if n is not None)

    def __post_init__(self):
        for name in ("price_places", "amount_places", "fixing_places", "average_places"):
            value = getattr(self, name)
            if value is not None:
                _int(value, name, InvalidSwapPriceRuleError)
        if self.mode not in _MODES:
            raise InvalidSwapPriceRuleError(f"Rounding mode must be one of {sorted(_MODES)}")

    def round_price(self, price: Decimal) -> Decimal:
        return price if self.price_places is None else price.quantize(Decimal(1).scaleb(-self.price_places),
                                                                       rounding=_MODES[self.mode])

    def places_for(self, currency: str) -> int:
        """Decimal places for an amount in ``currency``."""
        if self.amount_places is not None:
            return self.amount_places
        return currency_minor_digits(currency)

    def round_amount(self, amount: Decimal, currency: str) -> Decimal:
        return amount.quantize(Decimal(1).scaleb(-self.places_for(currency)), rounding=_MODES[self.mode])


def currency_minor_digits(currency: str) -> int:
    """The number of minor-unit digits of ``currency`` in the shared currency catalogue."""
    from ...core.units.currencies import CURRENCY_CATALOG

    try:
        definition = CURRENCY_CATALOG.resolve(str(currency))
    except Exception as exc:  # the catalogue raises its own lookup errors
        raise InvalidSwapPriceRuleError(f"{currency} is not in the currency catalogue; state amount_places") from exc
    digits = getattr(definition, "minor_digits", None)
    if digits is None:
        raise InvalidSwapPriceRuleError(f"The catalogue gives no minor units for {currency}; state amount_places")
    return digits
