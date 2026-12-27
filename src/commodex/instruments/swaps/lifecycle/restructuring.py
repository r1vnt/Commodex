"""Restructuring: blend-and-extend (section 13.2).

The remaining periods and the new periods share one blended fixed price.
The blended price is supplied: a real one depends on volumes, discounting
and dealer charges. :func:`illustrative_blended_price` shows only the
undiscounted, volume-weighted arithmetic and must never be booked.

Periods that are settled keep their old price. A partly fixed period needs
the usual stated rule. The extension must leave every existing period's
dates unchanged; if it would reshape one (a stub moving, say) it is refused.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from fractions import Fraction

from ..enums import AmendmentKind, LegKind, PeriodChange, QuantityKind
from ..exceptions import InvalidSwapAmendmentError
from ..identifiers import PeriodId, period_id_for
from ..legs.fixed import base_fixed_price
from ..settlement.determination import PeriodStatus
from ..types import ScheduledVolume
from .amendments import (
    AffectedPeriod,
    PartlyFixedRule,
    PeriodKey,
    SwapVersion,
    SwapVersionHistory,
    _blend,
    _plan,
    _protected_keys,
    _status_map,
    _text,
    _with_legs,
    price_schedule,
)

__all__ = [
    "BlendAndExtend",
    "blend_and_extend",
    "illustrative_blended_price",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class _Span:
    """A new period's identity and dates, known before its leg's terms cover it."""

    period_id: PeriodId
    accrual_start: date
    accrual_end: date


@dataclass(frozen=True, slots=True, kw_only=True)
class BlendAndExtend:
    """What a blend-and-extend agreed, read back from its version."""

    version: int
    fixed_leg_id: str
    old_prices: tuple[Decimal, ...]  # the distinct prices the blended periods had
    blended_price: Decimal
    old_termination_date: date
    new_termination_date: date
    blended_periods: tuple[PeriodKey, ...]  # remaining periods now at the blended price
    added_periods: tuple[PeriodKey, ...]
    market_price: Decimal | None = None
    financing_note: str | None = None

    @classmethod
    def from_version(cls, version: SwapVersion) -> BlendAndExtend:
        if version.kind is not AmendmentKind.BLEND_AND_EXTEND:
            raise InvalidSwapAmendmentError(f"Version {version.version} is not a blend-and-extend")
        d = version.details
        leg = d["fixed_leg_id"]
        return cls(version=version.version, fixed_leg_id=leg,
                   old_prices=tuple(Decimal(p) for p in d["old_prices"].split(",") if p),
                   blended_price=Decimal(d["blended_price"]),
                   old_termination_date=date.fromisoformat(d["old_termination_date"]),
                   new_termination_date=date.fromisoformat(d["new_termination_date"]),
                   blended_periods=tuple(a.key for a in version.affected if str(a.leg_id) == leg
                                         and a.change in (PeriodChange.AMENDED, PeriodChange.SPLIT)),
                   added_periods=tuple(a.key for a in version.affected if a.change is PeriodChange.ADDED),
                   market_price=Decimal(d["market_price"]) if "market_price" in d else None,
                   financing_note=d.get("financing_note"))


def illustrative_blended_price(segments: Sequence[tuple[Decimal, Decimal]]) -> Decimal:
    """Volume-weighted price of ``(price, volume)`` segments, undiscounted. An illustration only.

    12 months at $80.00 and 12 months at $68.00, equal volumes, gives $74.00.
    """
    total = sum(Fraction(str(v)) for _, v in segments)
    if total <= 0:
        raise InvalidSwapAmendmentError("The segments need a positive total volume")
    exact = sum(Fraction(str(p)) * Fraction(str(v)) for p, v in segments) / total
    value = Decimal(exact.numerator) / Decimal(exact.denominator)
    return value


def blend_and_extend(history: SwapVersionHistory, statuses: Sequence[PeriodStatus], *, fixed_leg_id: str,
                     blended_price, new_termination_date: date, effective_date: date, recorded_at: datetime,
                     amendment_id: str, partly_fixed: PartlyFixedRule | None = None,
                     extension_quantities: Mapping[str, Mapping[date, Decimal]] | None = None,
                     market_price=None, financing_note: str | None = None,
                     description: str | None = None, calendar=None) -> SwapVersionHistory:
    """Extend the swap to ``new_termination_date`` and put remaining and new fixed periods on ``blended_price``.

    Legs with a constant or rate-based volume extend on the same terms. A leg
    with scheduled volumes needs ``extension_quantities[leg_id]`` by period
    start for every new period. ``financing_note`` records any financing the
    blend embeds (e.g. an out-of-the-money position rolled into later periods).
    """
    instrument = history.instrument
    if new_termination_date <= instrument.termination_date:
        raise InvalidSwapAmendmentError(
            f"An extension ends after the current termination date {instrument.termination_date}")
    fixed = instrument.leg(fixed_leg_id)
    if fixed.kind is not LegKind.FIXED:
        raise InvalidSwapAmendmentError(f"Leg {fixed.leg_id} is not a fixed leg")
    blended_price = Decimal(str(blended_price))
    status_map = _status_map(instrument, statuses, [fixed])
    plan = _plan(instrument, fixed, status_map, effective_date, partly_fixed)
    extension_quantities = {str(k): dict(v) for k, v in (extension_quantities or {}).items()}

    new_legs, affected = {}, []
    for leg in instrument.legs:
        current = instrument.periods(leg.leg_id)
        spans = [(e.calculation_start, e.calculation_end)
                 for e in leg.schedule.periods(instrument.effective_date, new_termination_date, calendar=calendar)]
        for old, (start, end) in zip(current, spans, strict=False):
            if (old.accrual_start, old.accrual_end) != (start, end):
                raise InvalidSwapAmendmentError(
                    f"Extending to {new_termination_date} reshapes period {old.period_id} of leg {leg.leg_id} "
                    f"({old.accrual_start}..{old.accrual_end} becomes {start}..{end})")
        added = [_Span(period_id=period_id_for(leg.leg_id, i), accrual_start=start, accrual_end=end)
                 for i, (start, end) in enumerate(spans) if i >= len(current)]
        if not added:
            raise InvalidSwapAmendmentError(f"Extending to {new_termination_date} adds no period to leg {leg.leg_id}")
        affected += [AffectedPeriod(leg_id=leg.leg_id, period_id=p.period_id, change=PeriodChange.ADDED,
                                    after=_text(blended_price) if leg.leg_id == fixed.leg_id else None)
                     for p in added]
        rule = leg.quantity_rule
        if rule.schedule:
            given = extension_quantities.get(str(leg.leg_id), {})
            missing = [p.accrual_start for p in added if p.accrual_start not in given]
            if missing:
                raise InvalidSwapAmendmentError(
                    f"Leg {leg.leg_id} has scheduled volumes; state its volume for {', '.join(map(str, missing))}")
            field_name = "share" if rule.kind is QuantityKind.PRODUCTION_LINKED else (
                "rate" if any(v.rate is not None for v in rule.schedule) else "quantity")
            rule = replace(rule, schedule=(*rule.schedule, *(
                ScheduledVolume(period_start=p.accrual_start, **{field_name: Decimal(str(given[p.accrual_start]))})
                for p in added)))
        new_leg = replace(leg, quantity_rule=rule)
        if leg.leg_id == fixed.leg_id:
            prices = {p.period_id: blended_price for p in (*plan.amended, *added)}
            old_prices = []
            for p in plan.amended:
                old_prices.append(base_fixed_price(leg.price_rule, p.accrual_start))
                affected.append(AffectedPeriod(leg_id=leg.leg_id, period_id=p.period_id, change=PeriodChange.AMENDED,
                                               before=_text(old_prices[-1]), after=_text(blended_price)))
            for p, before, total in plan.split:
                old = base_fixed_price(leg.price_rule, p.accrual_start)
                old_prices.append(old)
                prices[p.period_id] = _blend(old, blended_price, before, total, partly_fixed.places, "price")
                affected.append(AffectedPeriod(leg_id=leg.leg_id, period_id=p.period_id, change=PeriodChange.SPLIT,
                                               before=_text(old), after=_text(prices[p.period_id]),
                                               split_date=partly_fixed.split_date, days_before_split=before,
                                               days_total=total))
            affected += [AffectedPeriod(leg_id=leg.leg_id, period_id=p.period_id,
                                        change=PeriodChange.KEPT_ON_OLD_TERMS) for p in plan.old_terms]
            current_prices = {p.period_id: base_fixed_price(leg.price_rule, p.accrual_start) for p in current}
            new_leg = replace(new_leg, price_rule=replace(
                leg.price_rule, fixed_price=None,
                fixed_schedule=price_schedule(leg, (*current, *added), {**current_prices, **prices})))
        new_legs[leg.leg_id] = new_leg

    details = {"fixed_leg_id": str(fixed.leg_id), "blended_price": _text(blended_price),
               "old_prices": ",".join(dict.fromkeys(_text(p) for p in old_prices)),
               "old_termination_date": instrument.termination_date.isoformat(),
               "new_termination_date": new_termination_date.isoformat()}
    if market_price is not None:
        details["market_price"] = _text(Decimal(str(market_price)))
    if financing_note:
        details["financing_note"] = financing_note
    version = history.next_version()
    return history.append(SwapVersion(
        version=version,
        instrument=_with_legs(instrument, new_legs, version, termination_date=new_termination_date),
        kind=AmendmentKind.BLEND_AND_EXTEND, effective_date=effective_date, recorded_at=recorded_at,
        amendment_id=amendment_id, affected=tuple(affected), protected=_protected_keys({fixed.leg_id: plan}),
        trade=history.trade, details=details, description=description))
