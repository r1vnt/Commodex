"""Benchmark transition: the reference changed for periods not yet fixed.

Periods with no fixing yet move to the replacement benchmark, plus any
agreed adjustment spread. Periods already fixed, or settled, keep the old
benchmark: the new version governs only the periods it lists, so their
amounts never change. A period part-way through fixing follows the stated
rule: it completes on the old benchmark, or it is split at a date, with old
fixings before it and replacement fixings from it, weighted by fixing days.

The spread enters the price as the contract applies it to the benchmark:
replacing a benchmark of weight ``w`` on a leg with multiplier ``m`` adds
``m x w x spread`` to the leg's differential.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from fractions import Fraction

from ...base.references import BenchmarkReference
from ..enums import (
    AmendmentKind,
    AmountStatus,
    LegKind,
    PartlyFixedTreatment,
    PeriodChange,
    PeriodFixingState,
)
from ..exceptions import InvalidSwapAmendmentError
from ..legs.base import LegInputs, combine_status, finish, observe
from ..settlement.determination import PeriodStatus, period_status
from .amendments import (
    AffectedPeriod,
    PartlyFixedRule,
    PeriodKey,
    SwapVersion,
    SwapVersionHistory,
    _period,
    _status_map,
    _with_legs,
    is_protected,
)

__all__ = [
    "BenchmarkTransition",
    "split_period_status",
    "transition_benchmark",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class BenchmarkTransition:
    """What a transition agreed, read back from its version."""

    version: int
    leg_id: str
    old_benchmark_id: str
    new_benchmark_id: str
    adjustment_spread: Decimal
    source: str
    moved: tuple[PeriodKey, ...]
    split: tuple[PeriodKey, ...]
    kept_on_old: tuple[PeriodKey, ...]

    @classmethod
    def from_version(cls, version: SwapVersion) -> BenchmarkTransition:
        if version.kind is not AmendmentKind.BENCHMARK_TRANSITION:
            raise InvalidSwapAmendmentError(f"Version {version.version} is not a benchmark transition")
        d = version.details

        def keys(change: PeriodChange) -> tuple[PeriodKey, ...]:
            return tuple(a.key for a in version.affected if a.change is change)

        return cls(version=version.version, leg_id=d["leg_id"], old_benchmark_id=d["old_benchmark_id"],
                   new_benchmark_id=d["new_benchmark_id"], adjustment_spread=Decimal(d["adjustment_spread"]),
                   source=d["source"], moved=keys(PeriodChange.AMENDED), split=keys(PeriodChange.SPLIT),
                   kept_on_old=keys(PeriodChange.KEPT_ON_OLD_TERMS))


def transition_benchmark(history: SwapVersionHistory, statuses, *, leg_id: str, old_benchmark_id: str,
                         new_benchmark: BenchmarkReference, effective_date: date, recorded_at: datetime,
                         amendment_id: str, source: str, adjustment_spread=0,
                         partly_fixed: PartlyFixedRule | None = None,
                         description: str | None = None) -> SwapVersionHistory:
    """Move ``leg_id`` from ``old_benchmark_id`` to ``new_benchmark`` for periods not yet fixed.

    ``source`` names who decided the replacement and spread (the fallback
    provisions, a protocol, the calculation agent). A split is supported for
    a leg on a single benchmark paid in its price currency; otherwise state
    that partly fixed periods complete on the old benchmark.
    """
    if not str(source).strip():
        raise InvalidSwapAmendmentError("State who decided the replacement benchmark")
    instrument = history.instrument
    leg = instrument.leg(leg_id)
    if leg.kind not in (LegKind.FLOATING, LegKind.TOTAL_RETURN):
        raise InvalidSwapAmendmentError(f"Leg {leg.leg_id} has no benchmark to replace")
    rule = leg.price_rule
    ids = [b.benchmark_id for b in rule.benchmarks]
    if old_benchmark_id not in ids:
        raise InvalidSwapAmendmentError(f"Leg {leg.leg_id} does not reference {old_benchmark_id}")
    if new_benchmark.benchmark_id in ids:
        raise InvalidSwapAmendmentError(f"Leg {leg.leg_id} already references {new_benchmark.benchmark_id}")
    old = rule.benchmarks[ids.index(old_benchmark_id)]
    for attr in ("currency", "unit"):
        a, b = getattr(old, attr), getattr(new_benchmark, attr)
        if a is not None and b is not None and a != b:
            raise InvalidSwapAmendmentError(
                f"The replacement is quoted in a different {attr} ({b} against {a}); state a converted benchmark")
    spread = Decimal(str(adjustment_spread))
    weight = rule.weights[ids.index(old_benchmark_id)] if rule.weights else Decimal(1)
    new_rule = replace(rule, benchmarks=tuple(new_benchmark if b.benchmark_id == old_benchmark_id else b
                                              for b in rule.benchmarks),
                       differential=rule.differential + rule.multiplier * weight * spread)
    split_ok = len(rule.benchmarks) == 1 and not leg.converted and rule.formula is None
    if partly_fixed is not None and partly_fixed.treatment is PartlyFixedTreatment.SPLIT and not split_ok:
        raise InvalidSwapAmendmentError(
            "A split transition needs a single-benchmark leg paid in its price currency; state that partly "
            "fixed periods complete on the old benchmark instead")

    status_map = _status_map(instrument, statuses, [leg])
    affected, partly = [], []
    for p in instrument.periods(leg.leg_id):
        status = status_map[PeriodKey(leg.leg_id, p.period_id)]
        if is_protected(status) or status.fixing_state in (PeriodFixingState.FIXED, PeriodFixingState.CORRECTED):
            continue
        if status.fixing_state is PeriodFixingState.NOT_STARTED:
            affected.append(AffectedPeriod(leg_id=leg.leg_id, period_id=p.period_id, change=PeriodChange.AMENDED,
                                           before=old_benchmark_id, after=new_benchmark.benchmark_id))
        else:
            partly.append(p)
    if partly and partly_fixed is None:
        raise InvalidSwapAmendmentError(
            f"Periods {', '.join(str(p.period_id) for p in partly)} are part-way through fixing; state whether they "
            "complete on the old benchmark or split at a date")
    for p in partly:
        if partly_fixed.treatment is PartlyFixedTreatment.COMPLETE_ON_OLD_TERMS:
            affected.append(AffectedPeriod(leg_id=leg.leg_id, period_id=p.period_id,
                                           change=PeriodChange.KEPT_ON_OLD_TERMS))
            continue
        start, end = rule.fixing_window(p.accrual_start, p.accrual_end)
        if not start < partly_fixed.split_date <= end:
            raise InvalidSwapAmendmentError(
                f"The split date {partly_fixed.split_date} is not inside the fixing window of {p.period_id}")
        affected.append(AffectedPeriod(leg_id=leg.leg_id, period_id=p.period_id, change=PeriodChange.SPLIT,
                                       before=old_benchmark_id, after=new_benchmark.benchmark_id,
                                       split_date=partly_fixed.split_date))
    if not any(a.change in (PeriodChange.AMENDED, PeriodChange.SPLIT) for a in affected):
        raise InvalidSwapAmendmentError(f"Every period of leg {leg.leg_id} has already fixed")
    details = {"leg_id": str(leg.leg_id), "old_benchmark_id": old_benchmark_id,
               "new_benchmark_id": new_benchmark.benchmark_id, "adjustment_spread": format(spread, "f"),
               "source": str(source)}
    if partly_fixed is not None and partly_fixed.places is not None:
        details["split_places"] = str(partly_fixed.places)
    protected = tuple(PeriodKey(leg.leg_id, p.period_id) for p in instrument.periods(leg.leg_id)
                      if is_protected(status_map[PeriodKey(leg.leg_id, p.period_id)]))
    version = history.next_version()
    return history.append(SwapVersion(
        version=version, instrument=_with_legs(instrument, {leg.leg_id: replace(leg, price_rule=new_rule)}, version),
        kind=AmendmentKind.BENCHMARK_TRANSITION, effective_date=effective_date, recorded_at=recorded_at,
        amendment_id=amendment_id, affected=tuple(affected), protected=protected, trade=history.trade,
        details=details, description=description))


def split_period_status(old_instrument, new_instrument, key: PeriodKey, change: AffectedPeriod, inputs, *,
                        as_of: date, calendar=None, payments=(), corrections=(),
                        places: int | None = None) -> PeriodStatus:
    """A split period: old fixings before the split date, replacement fixings from it, weighted by fixing days."""
    inputs = inputs or LegInputs()
    old_leg, new_leg = old_instrument.leg(key.leg_id), new_instrument.leg(key.leg_id)
    period = _period(new_instrument, key)
    (old_b, start, end), = old_leg.price_rule.benchmark_windows(period.accrual_start, period.accrual_end)
    (new_b, _, _), = new_leg.price_rule.benchmark_windows(period.accrual_start, period.accrual_end)
    split = change.split_date
    before = observe(old_b.benchmark_id, start, split - timedelta(days=1), inputs,
                     averaging=old_leg.price_rule.averaging, rounding=old_leg.rounding)
    after = observe(new_b.benchmark_id, split, end, inputs, averaging=new_leg.price_rule.averaging,
                    rounding=new_leg.rounding)
    n_old, n_new = len(before.expected), len(after.expected)
    status = combine_status((before.status, after.status))
    price = None
    if status is not AmountStatus.UNRESOLVED and before.value is not None and after.value is not None:
        old_rule, new_rule = old_leg.price_rule, new_leg.price_rule
        p_old = Fraction(old_rule.multiplier * before.value + old_rule.differential)
        p_new = Fraction(new_rule.multiplier * after.value + new_rule.differential)
        exact = (p_old * n_old + p_new * n_new) / (n_old + n_new)
        price = Decimal(exact.numerator) / Decimal(exact.denominator)
        if Fraction(price) != exact:
            if places is None:
                raise InvalidSwapAmendmentError(
                    f"The split price of {key} is not an exact decimal; the transition must state places")
            price = price.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_EVEN)
    quantity = period.quantity
    amount = finish(new_leg, period, price=price, quantity=quantity,
                    price_amount=None if price is None or quantity is None else price * quantity,
                    status=status if price is not None else AmountStatus.UNRESOLVED, inputs=inputs,
                    observations=(before, after), missing=(*before.requirement_keys, *after.requirement_keys),
                    components={"split_date": split.isoformat(), "fixings_before_split": str(n_old),
                                "fixings_from_split": str(n_new)})
    return period_status(new_leg, period, amount, as_of=as_of, payments=payments,
                         corrections=[str(c.correction_id) for c in corrections])

