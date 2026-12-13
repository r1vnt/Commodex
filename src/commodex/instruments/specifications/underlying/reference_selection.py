"""Bind contractual selectors to point-in-time evidence supplied by the caller."""

from dataclasses import dataclass
from datetime import date, datetime

from ....core.calendar.cycles.generation import get_nth_contract
from ....core.calendar.lifecycle.enums import InstrumentType
from ....core.calendar.lifecycle.types import instant
from ....core.calendar.rolling.contract_selection import select_roll_contract
from ....core.calendar.rolling.eligibility import validate_roll_eligibility
from ....core.calendar.tenors import tenor_to_date_range
from ..identifiers import _text
from .benchmark import BenchmarkUnderlying, ExternalUnderlying
from .enums import ReferenceSelection
from .futures import FuturesUnderlying
from .types import UnderlyingSchedule, UnderlyingSpecification


@dataclass(frozen=True, slots=True)
class PublishedReference:
    """One revision of a supplied observation or external identity."""

    reference_id: str
    observation_date: date
    value_id: str
    published_at: datetime
    recorded_at: datetime

    def __post_init__(self):
        for name in ("reference_id", "value_id"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
        if type(self.observation_date) is not date:
            raise TypeError("Expected observation date")
        for name in ("published_at", "recorded_at"):
            object.__setattr__(self, name, instant(getattr(self, name)).value)


def select_contract(source: FuturesUnderlying, contracts, *, as_of, trading_available,
                    delivery_period=None, outgoing=None, observation_provider=None):
    """Rank eligible listed tenors. Availability is a trusted (contract, cutoff) lookup."""
    cutoff = instant(as_of)
    candidates = tuple(c for c in contracts if c.reference.product_id == source.product_id
                       and c.reference.instrument_type == InstrumentType.FUTURES)
    if len({c.contract_id for c in candidates}) != len(candidates):
        raise ValueError("Duplicate contract in reference inventory")

    def eligibility(contract):
        return validate_roll_eligibility(
            contract, as_of=cutoff, trading_available=trading_available(contract, cutoff) is True,
        )

    mode = source.selection
    if mode == ReferenceSelection.ROLLING:
        if outgoing is None or outgoing not in candidates:
            raise ValueError("Rolling requires the outgoing product contract in the inventory")
        # Reject look-ahead in the anchor even when it has ceased to trade.
        evidence = eligibility(outgoing)
        if ("confirmed_listing" not in evidence.satisfied_constraints
                or "lifecycle_information_cutoff" not in evidence.satisfied_constraints
                or outgoing.is_projected):
            raise ValueError("Unknown outgoing listing at cutoff")
        return select_roll_contract(outgoing, candidates, source.roll_selector, as_of=cutoff,
                                    eligibility=eligibility, observation_provider=observation_provider)
    eligible = [c for c in candidates if eligibility(c).eligible]
    if mode == ReferenceSelection.FIXED_CONTRACT:
        matches = [c for c in eligible if c.contract_id == source.instrument_id]
    elif mode == ReferenceSelection.DELIVERY_MATCHED:
        if delivery_period is None:
            raise ValueError("Expected a Calendar delivery date range")
        matches = [c for c in eligible if tenor_to_date_range(c.reference.tenor) == delivery_period]
    elif mode == ReferenceSelection.FIXED_PROMPT_DATE:
        matches = [c for c in eligible if getattr(c.reference.tenor, "prompt_date", None)
                   == source.prompt_date]
    else:
        rank = 2 if mode == ReferenceSelection.SECOND_MONTH else 1 + (source.month_offset or 0)
        tenors = tuple(dict.fromkeys(c.reference.tenor for c in eligible))
        selected = get_nth_contract(tenors, rank, as_of=cutoff)
        matches = [c for c in eligible if c.reference.tenor == selected]
    if len(matches) != 1:
        raise LookupError("Expected exactly one eligible underlying contract")
    return matches[0]


def resolve_reference(underlying: UnderlyingSpecification | UnderlyingSchedule, *,
                      effective_date: date, as_of, observations=(), **selection):
    """Resolve identities only. Composite weights and relationships stay on the definition."""
    cutoff = instant(as_of).value
    entry = underlying.at(effective_date, as_of=cutoff)
    source = entry.source
    if entry.components:
        rows = tuple(observations)
        if "contracts" in selection:
            selection["contracts"] = tuple(selection["contracts"])
        return tuple(resolve_reference(c, effective_date=effective_date, as_of=cutoff,
                                       observations=rows, **selection) for c in entry.components)
    if isinstance(source, FuturesUnderlying):
        return select_contract(source, as_of=cutoff, **selection)
    if isinstance(source, BenchmarkUnderlying):
        key, day = source.benchmark_id, source.observation_date or effective_date
    elif isinstance(source, ExternalUnderlying):
        key, day = source.reference_id, effective_date
    else:
        return source
    rows = []
    for row in observations:
        if not isinstance(row, PublishedReference):
            raise TypeError("Expected PublishedReference observations")
        if (row.reference_id == key and row.observation_date == day
                and row.published_at <= cutoff and row.recorded_at <= cutoff):
            rows.append(row)
    if not rows:
        raise LookupError(f"No visible reference for {key} on {day}")
    latest = max(r.published_at for r in rows)
    winners = {r for r in rows if r.published_at == latest}
    if len(winners) != 1:
        raise ValueError("Ambiguous published reference")
    return winners.pop()
