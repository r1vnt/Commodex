"""The fixings, volumes, elections and rates each swap period needs before it can be determined.

Requirements are listed per leg period, so a resolver can tell which periods
are complete and which are still waiting. Nothing here observes or assumes a
value: a requirement only says what must be supplied, and by when.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from ...core.calendar import business_days as bd
from .enums import FxConversionKind, LegKind
from .identifiers import FixingGroupId, LegId, PeriodId
from .legs.base import volume_key

__all__ = ["RequirementKind", "SwapRequirement", "SwapRequirements", "requirements_for"]


class RequirementKind(StrEnum):
    FIXING = "fixing"  # benchmark prices over a window
    RATE = "rate"  # a financing rate benchmark
    VOLUME = "volume"  # reported production or another supplied quantity
    FX = "fx"  # an FX fixing converting a price or payment
    ELECTION = "election"  # a party's exercise of a feature


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapRequirement:
    """One input a swap needs.

    ``key`` identifies what is observed (a benchmark id, a production key, a
    currency pair or a feature id). ``window_start``/``window_end`` bound the
    observations; ``needed_by`` is the date the period's amount is meant to
    be determined. Period-less requirements (feature elections) have no
    ``period_id``.
    """

    kind: RequirementKind
    key: str
    leg_id: LegId | None = None
    period_id: PeriodId | None = None
    fixing_group: FixingGroupId | None = None
    window_start: date | None = None
    window_end: date | None = None
    needed_by: date | None = None
    description: str = ""


@dataclass(frozen=True, slots=True)
class SwapRequirements:
    """Every requirement of a swap, in leg, period and kind order."""

    items: tuple[SwapRequirement, ...]

    def __iter__(self) -> Iterator[SwapRequirement]:
        return iter(self.items)

    def __len__(self) -> int:
        return len(self.items)

    def of_kind(self, kind: RequirementKind | str) -> tuple[SwapRequirement, ...]:
        kind = RequirementKind(kind)
        return tuple(r for r in self.items if r.kind is kind)

    def for_period(self, period_id: PeriodId | str) -> tuple[SwapRequirement, ...]:
        return tuple(r for r in self.items if r.period_id == period_id)

    def due_by(self, day: date) -> tuple[SwapRequirement, ...]:
        """Requirements whose amounts are meant to be determined on or before ``day``."""
        return tuple(r for r in self.items if r.needed_by is not None and r.needed_by <= day)

    @property
    def keys(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(r.key for r in self.items))


def _fx_date(payment: date, offset: int, calendar) -> date:
    return bd.add_business_days(payment, -offset, calendar) if offset else payment


def requirements_for(instrument, *, calendar=None) -> SwapRequirements:
    """What ``instrument`` (a SwapInstrument) needs, period by period.

    * a floating, formula or total-return leg needs each benchmark over each period's fixing window;
    * a financing leg on a rate benchmark needs that rate over the period;
    * a production-linked quantity needs the reported volume for each period;
    * a floating FX conversion needs a fixing before each payment;
    * a feature that a party exercises needs that party's election.
    """
    settlement = instrument.settlement_terms
    items: list[SwapRequirement] = []
    for leg in instrument.legs:
        rule = leg.price_rule
        observed_kind = RequirementKind.RATE if rule.kind is LegKind.FINANCING else RequirementKind.FIXING
        conversions = [c for c in (
            settlement.fx_for(rule.price_currency, leg.payment_currency) if leg.converted else None,
            settlement.fx_for(leg.payment_currency, settlement.settlement_currency)
            if settlement.settlement_currency not in (None, leg.payment_currency) else None)
            if c is not None and c.kind is FxConversionKind.FLOATING_FIXING]
        for period in instrument.periods(leg.leg_id, calendar=calendar):
            for benchmark, start, end in rule.benchmark_windows(period.accrual_start, period.accrual_end):
                if rule.kind is LegKind.TOTAL_RETURN and period.index:
                    # the level at the previous period's last observation starts this period
                    start = bd.add_business_days(period.accrual_start, -1, calendar)
                items.append(SwapRequirement(
                    kind=observed_kind, key=benchmark.benchmark_id, leg_id=leg.leg_id, period_id=period.period_id,
                    fixing_group=FixingGroupId(f"{period.period_id}:{benchmark.benchmark_id}:{start}"),
                    window_start=start, window_end=end, needed_by=period.determination_date,
                    description=f"{benchmark.benchmark_id} fixings for {period.period_id}"))
            if not leg.quantity_rule.known_in_advance:
                items.append(SwapRequirement(
                    kind=RequirementKind.VOLUME, key=leg.quantity_rule.production_key, leg_id=leg.leg_id,
                    period_id=period.period_id, window_start=period.accrual_start, window_end=period.accrual_end,
                    needed_by=period.determination_date,
                    description=(f"Reported {leg.quantity_rule.production_key} for {period.period_id}, supplied as "
                                 f"volumes[{volume_key(leg.quantity_rule.production_key, period.accrual_start, period.accrual_end)!r}]")))
            for conversion in conversions:
                fixing_day = _fx_date(period.payment_date, conversion.fixing_offset_days, calendar)
                items.append(SwapRequirement(
                    kind=RequirementKind.FX, key=f"{conversion.base}/{conversion.quote}", leg_id=leg.leg_id,
                    period_id=period.period_id, window_start=fixing_day, window_end=fixing_day,
                    needed_by=fixing_day, description=f"{conversion.fixing_source} FX fixing for {period.period_id}"))
    for feature in instrument.features:
        if feature.needs_election:
            dates = feature.terms.get("exercise_dates") or [feature.terms.get("extension_date")]
            first = min((d for d in dates if isinstance(d, date)), default=None)
            items.append(SwapRequirement(
                kind=RequirementKind.ELECTION, key=str(feature.feature_id),
                needed_by=first,
                description=f"{feature.holder.value} election under {feature.kind.value} feature "
                            f"{feature.feature_id}"))
    return SwapRequirements(tuple(items))
