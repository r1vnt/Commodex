"""Fixed and unfixed quantity by leg, benchmark and pricing period (section 16).

A floating leg period fixes as its fixings are published. The fixed part is
the published fixings' share of the period's total weight, and the rest is
unfixed: with 12 of 20 equally weighted fixings known on 10,000 barrels,
6,000 barrels are fixed and 4,000 remain unfixed. Weighted averages split
by weight, not by count, so a volume-weighted average whose later weights
are not yet known cannot be split and says so.

The stages are the shared :class:`~...base.enums.FixingStage` used by
futures, so a portfolio can combine average-price futures with swaps:
before averaging, averaging, awaiting final and final.

For a price based on futures, each unfixed day is mapped to the contract
pinned for it (:class:`..pricing.futures_based.PinnedSchedule`): a hedge
needs that contract, not only the calendar month.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, localcontext
from fractions import Fraction

from ....core.conventions.settlement.averaging import AveragingMethod
from ...base.enums import FixingStage
from ...base.parties import PartyRole
from ..base import SwapInstrument, SwapLeg, SwapLegPeriod
from ..enums import LegKind
from ..legs.base import LegInputs
from ..pricing.averaging import WeightBasis, split_average
from ..pricing.common_pricing import pricing_inputs
from ..pricing.futures_based import PinnedSchedule
from .volume import QuantityBasis, leg_sign, period_volume

__all__ = ["FixingStage", "SwapFixingSplit", "fixing_splits", "unfixed_by_contract"]

_BASES = {AveragingMethod.ARITHMETIC_MEAN: WeightBasis.EQUAL,
          AveragingMethod.VOLUME_WEIGHTED_MEAN: WeightBasis.VOLUME,
          AveragingMethod.TIME_WEIGHTED_MEAN: WeightBasis.DAYS,
          AveragingMethod.DELIVERY_HOUR_WEIGHTED_MEAN: WeightBasis.HOURS}


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapFixingSplit:
    """One benchmark's fixed and unfixed quantity in one leg period, signed from ``perspective``'s side.

    ``quantity`` is the leg volume times the benchmark's weight in the leg
    (a spread's second benchmark has weight -1). For a formula component the
    weight includes its stated conversion factor; slopes and thresholds are
    pricing, not quantity, and are not applied.
    """

    instrument_id: str
    leg_id: str
    period_id: str
    benchmark_id: str
    perspective: str
    stage: FixingStage
    weight: Decimal
    quantity: Decimal | None
    fixed_quantity: Decimal | None
    unfixed_quantity: Decimal | None
    unit: str
    quantity_basis: QuantityBasis
    weight_basis: WeightBasis
    fixed_fraction: Decimal | None  # known weight over total weight; None when later weights are unknown
    observed: int
    expected: int
    pricing_start: date
    pricing_end: date
    outstanding_days: tuple[date, ...] = ()
    outstanding_contracts: Mapping[date, str] = field(default_factory=dict)  # pinned contract per unfixed day
    exact: bool = True
    note: str | None = None

    @property
    def exposure_id(self) -> str:
        return f"{self.instrument_id}:{self.leg_id}:{self.period_id}:{self.benchmark_id}:fixing"


def _parts(leg: SwapLeg, period: SwapLegPeriod):
    """(benchmark id, weight, window start, window end, averaging) for each priced reference of a leg period."""
    rule = leg.price_rule
    if rule.formula is not None:
        for c in rule.formula.components:
            start, end = c.window(period.accrual_start, period.accrual_end)
            yield c.benchmark.benchmark_id, c.weight * c.conversion_factor, start, end, c.averaging
        return
    for (benchmark, start, end), weight in zip(rule.benchmark_windows(period.accrual_start, period.accrual_end),
                                               rule.weights, strict=True):
        yield benchmark.benchmark_id, weight, start, end, rule.averaging


def _scaled(quantity: Decimal | None, fraction: Fraction | None, precision: int) -> tuple[Decimal | None, bool]:
    if quantity is None or fraction is None:
        return None, True
    exact = Fraction(quantity) * fraction
    with localcontext() as ctx:
        ctx.prec = precision
        value = Decimal(exact.numerator) / Decimal(exact.denominator)
    return value, Fraction(value) == exact


def fixing_splits(instrument: SwapInstrument, *, as_of: date, perspective: PartyRole | str,
                  inputs: LegInputs | None = None, expected_volumes: Mapping[str, object] | None = None,
                  pinned: Mapping[tuple[str, str], PinnedSchedule] | None = None, calendar=None,
                  precision: int = 34) -> tuple[SwapFixingSplit, ...]:
    """Every floating benchmark's fixed and unfixed quantity in every leg period, at ``as_of``.

    Only fixings dated on or before ``as_of`` count. ``pinned`` maps
    ``(leg_id, period_id)`` to the futures schedule pinned for that period.
    Fixed legs carry no fixing exposure and give no record.
    """
    inputs = pricing_inputs(instrument, inputs or LegInputs())
    pinned = {(str(k[0]), str(k[1])): v for k, v in (pinned or {}).items()}
    found = []
    for leg in instrument.legs:
        if leg.kind not in (LegKind.FLOATING, LegKind.FORMULA, LegKind.TOTAL_RETURN):
            continue
        sign = leg_sign(leg, perspective)
        for period in instrument.periods(leg.leg_id, calendar=calendar):
            volume, basis = period_volume(leg, period, inputs, expected_volumes=expected_volumes)
            schedule = pinned.get((str(leg.leg_id), str(period.period_id)))
            for benchmark_id, weight, start, end, averaging in _parts(leg, period):
                found.append(_split(instrument, leg, period, benchmark_id, weight, start, end, averaging, volume,
                                    basis, sign, inputs, as_of, schedule, perspective, precision))
    return tuple(found)


def _split(instrument, leg, period, benchmark_id, weight, start, end, averaging, volume, basis, sign, inputs,
           as_of, schedule, perspective, precision) -> SwapFixingSplit:
    expected, _ = inputs.fixing_days(benchmark_id, start, end)
    series = inputs.series(benchmark_id)
    known = {d: series[d] for d in expected if d in series and d <= as_of}
    quantity = None if volume is None else sign * volume * weight
    note = None
    if averaging is None:
        method_basis = WeightBasis.EQUAL
        days = expected[-1:] if leg.price_rule.single_fixing_day == "last" else expected[:1]
        observed = sum(1 for d in days if d in known)
        fraction = Fraction(observed, len(days)) if days else Fraction(0)
        outstanding = tuple(d for d in days if d not in known)
        stage = FixingStage.FINAL if days and not outstanding else FixingStage.AWAITING_FINAL
        day_weight = dict.fromkeys(days, Decimal(1))
    else:
        method = AveragingMethod(averaging)
        method_basis = _BASES.get(method, WeightBasis.EQUAL)
        if method not in _BASES:
            note = f"{method.value} is not linear in each fixing; the split uses the share of fixing days"
        weights = inputs.weights.get(str(benchmark_id), {}) if method_basis in (WeightBasis.VOLUME,
                                                                                WeightBasis.HOURS) else None
        partial = split_average(expected, known, basis=method_basis, weights=weights, window_end=end)
        observed, outstanding = partial.m, tuple(partial.missing)
        total = partial.total_weight
        fraction = None if total is None else (
            Fraction(0) if total == 0 else Fraction(partial.known_weight) / Fraction(total))
        if fraction is None:
            note = "later weights are not yet known, so the fixed part cannot be split"
        day_weight = partial.weights if method_basis is not WeightBasis.EQUAL else dict.fromkeys(expected,
                                                                                                  Decimal(1))
        if observed == 0:
            stage = FixingStage.BEFORE_AVERAGING
        elif outstanding:
            stage = FixingStage.AVERAGING
        else:
            stage = FixingStage.FINAL if as_of >= period.determination_date else FixingStage.AWAITING_FINAL
    fixed, exact = _scaled(quantity, fraction, precision)
    contracts = {}
    if schedule is not None:
        pinned_days = set(schedule.days)
        contracts = {d: str(schedule.pin_on(d).instrument_id) for d in outstanding if d in pinned_days}
    return SwapFixingSplit(
        instrument_id=str(instrument.instrument_id), leg_id=str(leg.leg_id), period_id=str(period.period_id),
        benchmark_id=str(benchmark_id), perspective=PartyRole(perspective).value, stage=stage, weight=weight,
        quantity=quantity, fixed_quantity=fixed, unfixed_quantity=None if fixed is None else quantity - fixed,
        unit=leg.quantity_rule.unit, quantity_basis=basis, weight_basis=method_basis,
        fixed_fraction=None if fraction is None else _scaled(Decimal(1), fraction, precision)[0],
        observed=observed, expected=len(day_weight) if averaging is None else len(expected), pricing_start=start,
        pricing_end=end, outstanding_days=outstanding, outstanding_contracts=contracts, exact=exact,
        note=note)


def unfixed_by_contract(split: SwapFixingSplit, *, weights: Mapping[date, Decimal] | None = None,
                        precision: int = 34) -> dict[str, Decimal]:
    """The unfixed quantity of a futures-based split, by the contract pinned for each unfixed day.

    Each unfixed day carries its weight's share of the period's unfixed
    quantity; equal weights unless ``weights`` (per day) are given. Days with
    no pinned contract are reported under ``"unpinned"``.
    """
    if split.unfixed_quantity is None or not split.outstanding_days:
        return {}
    days = split.outstanding_days
    day_weights = {d: Fraction(weights[d]) if weights is not None else Fraction(1) for d in days}
    total = sum(day_weights.values())
    out: dict[str, Fraction] = {}
    for d in days:
        contract = split.outstanding_contracts.get(d, "unpinned")
        out[contract] = out.get(contract, Fraction(0)) + Fraction(split.unfixed_quantity) * day_weights[d] / total
    result = {}
    for contract, value in out.items():
        with localcontext() as ctx:
            ctx.prec = precision
            result[contract] = Decimal(value.numerator) / Decimal(value.denominator)
    return result
