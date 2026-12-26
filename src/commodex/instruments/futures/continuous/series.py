"""Build a continuous series, and the returns of holding it.

:func:`build_series` selects the contracts for each session, reads their
settlement prices as known at the cutoff, finds the rolls, measures them,
and adjusts each contract segment. Nothing later than the cutoff is used:
not prices, not revisions, not volume or open interest.

:meth:`ContinuousSeries.returns` measures each period from the contracts
held at its start, priced at its start and end. The jump between two
contracts is never a return, whatever the adjustment method.

A :class:`ContinuousSeries` is not an instrument: it has no instrument id,
type or terms, and it cannot be traded, held, margined or delivered.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from decimal import Decimal, localcontext
from enum import StrEnum

from ....core.calendar.lifecycle.types import ContractLifecycle
from ....core.calendar.rolling.enums import RollTriggerType
from ..base import FuturesInstrument
from ..exceptions import FuturesValidationError
from ..settlement.prices import SettlementPriceBook, SettlementPriceKind
from .adjustment import (
    ContractAdjustment,
    RollAdjustment,
    RollStatus,
    contract_adjustments,
    measure_roll,
)
from .constant_maturity import cm_selection
from .definition import (
    ContinuousSeriesDefinition,
    MaturityBasis,
    PriceField,
    RollDateConvention,
    RollWeighting,
)
from .lineage import (
    BuildLineage,
    SeriesValue,
    ValueComponent,
    ValueStatus,
    calendar_identity,
    fingerprint_values,
)
from .selection import ActivityObservation, Selection, select_on

__all__ = ["ContinuousSeries", "ReturnKind", "SeriesReturn", "build_series"]


class ReturnKind(StrEnum):
    DIFFERENCE = "difference"  # change in quoted price units
    SIMPLE = "simple"  # proportional change


@dataclass(frozen=True, slots=True, kw_only=True)
class SeriesReturn:
    start: date
    end: date
    value: Decimal | None
    contracts: tuple[str, ...]  # held over the period
    status: ValueStatus
    reason: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class ContinuousSeries:
    definition: ContinuousSeriesDefinition
    values: tuple[SeriesValue, ...]
    rolls: tuple[RollAdjustment, ...]
    adjustments: tuple[ContractAdjustment, ...]
    lineage: BuildLineage
    period_prices: tuple[tuple[str, date, Decimal | None], ...] = ()  # (contract, day, raw price) for returns

    def value_on(self, day: date) -> SeriesValue:
        for value in self.values:
            if value.day == day:
                return value
        raise KeyError(day)

    @property
    def resolved(self) -> bool:
        return all(v.status is ValueStatus.RESOLVED for v in self.values)

    def returns(self, kind: ReturnKind | str = ReturnKind.SIMPLE) -> tuple[SeriesReturn, ...]:
        """One return per consecutive pair of sessions, from the start-of-period holdings only."""
        kind = ReturnKind(kind)
        prices = {(c, d): p for c, d, p in self.period_prices}
        out = []
        for start, end in zip(self.values, self.values[1:]):
            held = start.components
            ids = tuple(c.instrument_id for c in held)
            begin = [prices.get((c.instrument_id, start.day)) for c in held]
            finish = [prices.get((c.instrument_id, end.day)) for c in held]
            missing = [c.instrument_id for c, a, b in zip(held, begin, finish) if a is None or b is None]
            if not held or missing:
                out.append(SeriesReturn(start=start.day, end=end.day, value=None, contracts=ids,
                                        status=ValueStatus.UNRESOLVED,
                                        reason=f"no price for {', '.join(missing)} at both ends"))
                continue
            with localcontext() as ctx:
                ctx.prec = self.definition.precision
                change = sum((c.weight * (b - a) for c, a, b in zip(held, begin, finish)), Decimal(0))
                base = sum((c.weight * a for c, a in zip(held, begin)), Decimal(0))
                if kind is ReturnKind.SIMPLE:
                    if base <= 0:
                        out.append(SeriesReturn(start=start.day, end=end.day, value=None, contracts=ids,
                                                status=ValueStatus.UNRESOLVED,
                                                reason="a proportional return needs a positive starting price"))
                        continue
                    value = change / base
                else:
                    value = change
            out.append(SeriesReturn(start=start.day, end=end.day, value=value, contracts=ids,
                                    status=ValueStatus.RESOLVED))
        return tuple(out)

    def to_rows(self) -> list[dict]:
        return [{"day": v.day, "value": v.value, "raw": v.raw_value, "status": v.status.value,
                 "contracts": ",".join(v.contracts), "weights": ",".join(str(c.weight) for c in v.components),
                 "roll": v.roll_index} for v in self.values]


def _select(definition, contracts, day, known_at, activity, calendar) -> Selection:
    if definition.weighting is RollWeighting.CONSTANT_MATURITY:
        return cm_selection(definition, contracts, day, calendar=calendar)
    return select_on(definition, contracts, day, known_at=known_at, activity=activity, calendar=calendar)


def _ts(value):
    return getattr(value, "value", value)


def contracts_as_known(contracts: Sequence[FuturesInstrument], known_at: datetime,
                       lifecycle_history: Mapping[str, Sequence[ContractLifecycle]] | None = None):
    """Each contract with the latest lifecycle recorded by ``known_at``.

    Returns the contracts and the ids whose lifecycle carries no recording
    time (used as given; listed in the lineage). A lifecycle recorded after
    the cutoff with no earlier version supplied is refused: listing status
    must not leak from the future.
    """
    out, untimed = [], []
    history = lifecycle_history or {}
    for contract in contracts:
        cid = str(contract.instrument_id)
        versions = [contract.lifecycle, *history.get(cid, ())]
        timed = [(_ts(v.recorded_as_of or v.as_of), v) for v in versions]
        known = [(t, v) for t, v in timed if t is not None and t <= known_at]
        if known:
            lifecycle = max(known, key=lambda tv: tv[0])[1]
        elif all(t is None for t, _ in timed):
            lifecycle = contract.lifecycle
            untimed.append(cid)
        else:
            raise FuturesValidationError(
                f"The lifecycle of {cid} was recorded after the cutoff {known_at.isoformat()}; supply the version "
                "known then in lifecycle_history")
        out.append(contract if lifecycle is contract.lifecycle else replace(contract, lifecycle=lifecycle))
    return tuple(out), tuple(untimed)


def build_series(definition: ContinuousSeriesDefinition, contracts: Sequence[FuturesInstrument],
                 sessions: Iterable[date], prices: SettlementPriceBook, *, known_at: datetime,
                 activity: Iterable[ActivityObservation] = (), calendar=None,
                 built_at: datetime | None = None,
                 lifecycle_history: Mapping[str, Sequence[ContractLifecycle]] | None = None) -> ContinuousSeries:
    """The series over ``sessions`` as known at ``known_at``.

    Prices, price revisions, volume, open interest and contract lifecycles
    are all taken as known at ``known_at``; ``lifecycle_history`` supplies
    earlier lifecycle versions by contract id.
    """
    if not isinstance(known_at, datetime) or known_at.utcoffset() is None:
        raise FuturesValidationError("known_at must be timezone-aware")
    sessions = sorted(set(sessions))
    if not sessions:
        raise FuturesValidationError("A series needs at least one session")
    if sessions[-1] > known_at.date():
        raise FuturesValidationError(f"Session {sessions[-1]} is after the cutoff {known_at.date()}")
    wrong = [str(c.instrument_id) for c in contracts if c.product_id != definition.product_id]
    if wrong:
        raise FuturesValidationError(f"Contracts of another product: {', '.join(wrong)}")
    contracts, untimed = contracts_as_known(contracts, known_at, lifecycle_history)
    activity = tuple(activity)
    precision = definition.precision
    kind = SettlementPriceKind.FINAL if definition.price_field is PriceField.FINAL else SettlementPriceKind.DAILY

    def price(contract_id, day):
        return prices.latest(contract_id, day, kind, known_at=known_at)

    selections: list[tuple[date, Selection | None, str]] = []
    for day in sessions:
        try:
            selections.append((day, _select(definition, contracts, day, known_at, activity, calendar), ""))
        except FuturesValidationError as problem:
            selections.append((day, None, str(problem)))

    cm = definition.weighting is RollWeighting.CONSTANT_MATURITY
    segments: list[str] = []
    rolls: list[RollAdjustment] = []
    roll_day_index: dict[date, int] = {}
    day_segment: dict[date, int] = {}  # the segment of each day's primary contract
    previous_day = None
    for day, selection, _ in selections:
        if selection is None or cm:
            continue
        primary = selection.holdings[0].instrument_id
        if not segments:
            segments.append(primary)
        elif primary != segments[-1]:
            old, new = segments[-1], primary
            measured = day if definition.roll_date is RollDateConvention.NEW_CONTRACT else previous_day
            index = len(rolls) + 1
            rolls.append(measure_roll(index, old, new, measured, price(old, measured), price(new, measured),
                                      definition.adjustment, precision=precision))
            roll_day_index[measured] = index
            segments.append(new)
        day_segment[day] = len(segments) - 1
        previous_day = day
    adjustments = contract_adjustments(tuple(segments), tuple(rolls), definition.adjustment, definition.direction,
                                       precision=precision) if segments else ()

    values, period_prices = [], {}
    for position, (day, selection, problem) in enumerate(selections):
        if selection is None:
            values.append(SeriesValue(day=day, value=None, status=ValueStatus.UNRESOLVED, components=(),
                                      reasons=(problem,)))
            continue
        components, reasons = [], []
        for holding in selection.holdings:
            cid = holding.instrument_id
            quote = price(cid, day)
            period_prices[(cid, day)] = quote.price if quote is not None else None
            if position + 1 < len(selections):  # the end-of-period price for returns
                after = selections[position + 1][0]
                nxt = price(cid, after)
                period_prices.setdefault((cid, after), nxt.price if nxt is not None else None)
            adj = None
            if not cm:
                # the primary leg is the day's segment; a weighted roll's incoming leg is the next one
                segment = day_segment[day] + (0 if cid == selection.holdings[0].instrument_id else 1)
                if segment < len(adjustments) and adjustments[segment].contract == cid:
                    adj = adjustments[segment]
            if quote is None:
                reasons.append(f"no {kind.value} settlement price for {cid} on {day} known by "
                               f"{known_at.isoformat()}")
            if adj is not None and not adj.resolved:
                reasons.append(f"{cid} adjustment depends on unresolved roll(s) "
                               f"{', '.join(str(i) for i in adj.depends_on if rolls[i - 1].status is RollStatus.UNRESOLVED)}")
            components.append(ValueComponent(
                instrument_id=cid, weight=holding.weight, raw_price=quote.price if quote is not None else None,
                price_version=quote.version if quote is not None else None,
                published_at=quote.published_at if quote is not None else None,
                segment=adj.segment if adj is not None else -1,
                addend=adj.addend if adj is not None and adj.resolved else Decimal(0),
                factor=adj.factor if adj is not None and adj.resolved else Decimal(1)))
        value = None
        if not reasons:
            with localcontext() as ctx:
                ctx.prec = precision
                value = sum((c.weight * c.adjusted_price for c in components), Decimal(0))
        values.append(SeriesValue(day=day, value=value,
                                  status=ValueStatus.UNRESOLVED if reasons else ValueStatus.RESOLVED,
                                  components=tuple(components), selection_reason=selection.reason,
                                  reasons=tuple(reasons), roll_index=roll_day_index.get(day)))
    values = tuple(values)
    lineage = BuildLineage(definition_key=definition.key, strategy_reference=definition.strategy_reference,
                           known_at=known_at, built_at=built_at or datetime.now(UTC), first_day=sessions[0],
                           last_day=sessions[-1], fingerprint=fingerprint_values(definition.key, values),
                           untimed_lifecycles=untimed, business_calendar=calendar_identity(calendar),
                           counts_business_days=_counts_business_days(definition))
    return ContinuousSeries(definition=definition, values=values, rolls=tuple(rolls), adjustments=adjustments,
                            lineage=lineage,
                            period_prices=tuple((c, d, p) for (c, d), p in sorted(period_prices.items(),
                                                                                  key=lambda kv: (kv[0][1], kv[0][0]))))



def _counts_business_days(definition) -> bool:
    """Whether this definition's roll dates depend on counting business days."""
    if definition.weighting is RollWeighting.WEIGHTED:
        return True  # the blend window is counted back from the roll date in business days
    if definition.weighting is RollWeighting.CONSTANT_MATURITY:
        return getattr(definition, "maturity_basis", None) is MaturityBasis.BUSINESS_DAYS
    trigger = definition.roll_strategy.trigger
    return trigger.trigger_type is not RollTriggerType.FIXED_DATE and trigger.lead_time.days > 0
