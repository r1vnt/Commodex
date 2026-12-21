"""Bitemporal historical contract cycle and listing event reconstruction."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import cmp_to_key
from typing import Any

from ..enums import CalendarStatus
from ..exceptions import (
    InvalidCycleError,
    ListingDataUnavailableError,
)
from ..tenors import compare_tenors
from ..types import CalendarProvenance, UTCTimestamp
from .base import ContractCycle, ContractListing
from .enums import ListingEventType, ListingStatus

# Precomputed frozensets avoid per-call set allocations inside hot loops.
_HORIZON_EVENT_TYPES = frozenset(
    {
        ListingEventType.LISTING_HORIZON_EXTENSION,
        ListingEventType.LISTING_HORIZON_REDUCTION,
    }
)
_LISTING_OPEN_EVENT_TYPES = frozenset(
    {
        ListingEventType.INITIAL_CONTRACT_LISTING,
        ListingEventType.ADDITIONAL_MATURITY_LISTING,
        ListingEventType.EXCEPTIONAL_CONTRACT_LISTING,
        ListingEventType.CONTRACT_RESUMPTION,
    }
)
_DELISTING_EVENT_TYPES = frozenset(
    {
        ListingEventType.INDIVIDUAL_MATURITY_DELISTING,
        ListingEventType.PRODUCT_DISCONTINUATION,
    }
)
_PROJECTED_CAL_STATUSES = frozenset(
    {CalendarStatus.PROJECTED, CalendarStatus.PROVISIONAL}
)
_EXCLUDED_LISTED_STATUSES = frozenset(
    {ListingStatus.DELISTED, ListingStatus.WITHDRAWN}
)
_ACTIVE_STATUSES = frozenset({ListingStatus.ACTIVE, ListingStatus.TRADABLE})
_CHAIN_STATUSES = frozenset(
    {ListingStatus.LISTED, ListingStatus.ACTIVE, ListingStatus.TRADABLE}
)

# Hoisted key functions avoid per-call closure/wrapper allocation.
_TENOR_SORT_KEY = cmp_to_key(compare_tenors)


def _event_sort_key(e: ListingEvent) -> tuple[datetime, datetime, str]:
    return (e.effective_at.value, e.recorded_at.value, e.event_id)  # type: ignore[union-attr]


@dataclass(frozen=True, slots=True)
class ListingEvent:
    """Append-only bitemporal listing or contract-cycle amendment record."""

    event_id: str
    product_id: str
    event_type: ListingEventType
    affected_tenors: tuple[Any, ...]
    published_at: UTCTimestamp | datetime | None
    recorded_at: UTCTimestamp | datetime
    effective_at: UTCTimestamp | datetime
    supersedes: tuple[str, ...]
    provenance: CalendarProvenance
    cycle: ContractCycle | None = None
    new_eligible_months: frozenset[int] | None = None
    new_max_horizon_months: int | None = None
    target_exchange_id: str | None = None

    def __post_init__(self) -> None:
        if type(self.event_id) is not str or not self.event_id.strip():
            raise InvalidCycleError("ListingEvent.event_id must be non-empty.")
        if type(self.product_id) is not str or not self.product_id.strip():
            raise InvalidCycleError("ListingEvent.product_id must be non-empty.")
        object.__setattr__(self, "event_type", ListingEventType.from_wire(self.event_type))

        # Avoid copying when already the target immutable container type.
        if type(self.affected_tenors) is not tuple:
            object.__setattr__(self, "affected_tenors", tuple(self.affected_tenors))
        if type(self.supersedes) is not tuple:
            object.__setattr__(self, "supersedes", tuple(self.supersedes))

        # Direct timestamp coercion avoids dynamic getattr() loop overhead.
        if self.published_at is not None and not isinstance(self.published_at, UTCTimestamp):
            object.__setattr__(self, "published_at", UTCTimestamp(self.published_at))
        if not isinstance(self.recorded_at, UTCTimestamp):
            object.__setattr__(self, "recorded_at", UTCTimestamp(self.recorded_at))
        if not isinstance(self.effective_at, UTCTimestamp):
            object.__setattr__(self, "effective_at", UTCTimestamp(self.effective_at))
        if not isinstance(self.provenance, CalendarProvenance):
            raise InvalidCycleError("ListingEvent.provenance must be CalendarProvenance.")
        if (self.new_eligible_months is not None and type(self.new_eligible_months) is not frozenset):
            object.__setattr__(self, "new_eligible_months", frozenset(self.new_eligible_months))


@dataclass(frozen=True, slots=True)
class ListingLedger:
    """Immutable append-only bitemporal history of cycles and :class:`ListingEvent` notices."""

    product_id: str
    events: tuple[ListingEvent, ...] = ()

    # Lazily cached sorted event tuple so repeated point-in-time queries avoid re-sorting.
    _sorted_events_cache: tuple[ListingEvent, ...] | None = field(default=None, init=False, repr=False, compare=False, hash=False)

    def sorted_events(self) -> tuple[ListingEvent, ...]:
        """Return events sorted by (effective_at, recorded_at, event_id), cached on first read."""
        cached = self._sorted_events_cache
        if cached is None:
            cached = tuple(sorted(self.events, key=_event_sort_key))
            object.__setattr__(self, "_sorted_events_cache", cached)
        return cached

    def append_event(self, event: ListingEvent) -> ListingLedger:
        if not isinstance(event, ListingEvent) or event.product_id != self.product_id:
            raise InvalidCycleError("ListingEvent product_id mismatches ledger.")
        eid = event.event_id
        if any(e.event_id == eid for e in self.events):
            raise InvalidCycleError(f"Duplicate ListingEvent {eid!r}.")
        return ListingLedger(self.product_id, (*self.events, event))


def _utc(value: Any) -> UTCTimestamp:
    return value if isinstance(value, UTCTimestamp) else UTCTimestamp(value)


def get_listing_events(source: ListingLedger | tuple[ListingEvent, ...] | list[ListingEvent], *, product_id: str | None = None,) -> tuple[ListingEvent, ...]:
    if isinstance(source, ListingLedger):
        # Fast path: reuse the ledger's cached sorted view.
        if product_id is not None and product_id != source.product_id:
            return ()
        return source.sorted_events()
    events = ((e for e in source if e.product_id == product_id) if product_id is not None else source)
    return tuple(sorted(events, key=_event_sort_key))


def get_listing_events_as_of(source: ListingLedger | tuple[ListingEvent, ...] | list[ListingEvent], as_of: datetime | UTCTimestamp, *, product_id: str | None = None, recorded_as_of: datetime | UTCTimestamp | None = None, include_unpublished: bool = False,) -> tuple[ListingEvent, ...]:
    """Filter events published and effective on or before ``as_of`` without look-ahead."""
    
    pub_cut = _utc(as_of)
    rec_cut = _utc(recorded_as_of) if recorded_as_of is not None else pub_cut

    if isinstance(source, ListingLedger):
        if product_id is not None and product_id != source.product_id:
            return ()
        raw = source.sorted_events()
        already_sorted = True
    else:
        raw = source
        already_sorted = False

    superseded: set[str] = set()
    visible: list[ListingEvent] = []
    append = visible.append
    update_superseded = superseded.update

    for ev in raw:
        if product_id is not None and not already_sorted and ev.product_id != product_id:
            continue
        if ev.recorded_at > rec_cut:  # type: ignore[operator]
            continue
        pub_at = ev.published_at
        if pub_at is None:
            if not include_unpublished:
                continue
        elif pub_at > pub_cut:  # type: ignore[operator]
            continue
        append(ev)
        if ev.supersedes:
            update_superseded(ev.supersedes)

    if superseded:
        visible = [ev for ev in visible if ev.event_id not in superseded]
    if not already_sorted:
        visible.sort(key=_event_sort_key)
    return tuple(visible)


def get_contract_cycle_as_of(source: ListingLedger | tuple[ListingEvent, ...] | list[ListingEvent] | ContractCycle, as_of: datetime | UTCTimestamp, *, product_id: str | None = None, recorded_as_of: datetime | UTCTimestamp | None = None, include_unpublished: bool = False,) -> ContractCycle:
    """Reconstruct the product :class:`ContractCycle` specification as of ``as_of``."""
    cutoff = _utc(as_of)
    if isinstance(source, ContractCycle):
        pub_at = source.provenance.published_at
        if pub_at is not None and pub_at > cutoff:
            raise ListingDataUnavailableError("ContractCycle was published after requested as_of.")
        if pub_at is None and not include_unpublished:
            raise ListingDataUnavailableError("ContractCycle publication time is unknown.")
        return source

    events = get_listing_events_as_of(source, cutoff, product_id=product_id, recorded_as_of=recorded_as_of, include_unpublished=include_unpublished,)
    active_cycle: ContractCycle | None = None
    for ev in events:
        # Events are sorted by effective_at, so we can stop once past cutoff.
        if ev.effective_at > cutoff:  # type: ignore[operator]
            break
        if ev.cycle is not None:
            active_cycle = ev.cycle
        elif active_cycle is not None:
            etype = ev.event_type
            if (etype == ListingEventType.CONTRACT_CYCLE_AMENDMENT and ev.new_eligible_months is not None):
                active_cycle = replace(active_cycle, eligible_months=ev.new_eligible_months, version=ev.event_id,)
            elif (etype in _HORIZON_EVENT_TYPES and ev.new_max_horizon_months is not None):
                active_cycle = replace(active_cycle, maximum_prompt_months=ev.new_max_horizon_months, version=ev.event_id,)
            elif (etype == ListingEventType.EXCHANGE_TRANSFER and ev.target_exchange_id is not None):
                active_cycle = replace(active_cycle, exchange_id=ev.target_exchange_id, version=ev.event_id)
            elif etype == ListingEventType.PRODUCT_DISCONTINUATION:
                active_cycle = replace(active_cycle, status=CalendarStatus.WITHDRAWN, version=ev.event_id)
    if active_cycle is None:
        raise ListingDataUnavailableError(f"No ContractCycle existed for {product_id!r} as of {cutoff.isoformat()}.")
    return active_cycle


def get_listing_rules_as_of(source: Any, as_of: datetime | UTCTimestamp, **options) -> tuple:
    cycle = get_contract_cycle_as_of(source, as_of, **options)
    return cycle.listing_rules


def get_listed_contracts_as_of(source: ListingLedger | tuple[ListingEvent, ...] | list[ListingEvent], as_of: datetime | UTCTimestamp, *, product_id: str | None = None, reference_date=None, recorded_as_of: datetime | UTCTimestamp | None = None, include_unpublished: bool = False,) -> tuple[ContractListing, ...]:
    """Reconstruct all contracts formally listed (and not delisted) as of ``as_of``."""
    cutoff = _utc(as_of)
    events = get_listing_events_as_of(source, cutoff, product_id=product_id, recorded_as_of=recorded_as_of, include_unpublished=include_unpublished,)
    by_tenor: dict[Any, ContractListing] = {}
    cycle: ContractCycle | None = None

    for ev in events:
        if ev.cycle is not None:
            cycle = ev.cycle
        if ev.effective_at > cutoff:  # type: ignore[operator]
            continue

        etype = ev.event_type
        if etype in _LISTING_OPEN_EVENT_TYPES:
            # Hoist event-level invariants outside the per-tenor loop.
            prod_id = ev.product_id
            ex_id = cycle.exchange_id if cycle is not None else "EXCHANGE.GENERIC"
            first_list = ev.published_at or ev.effective_at
            first_trade = ev.effective_at
            rule_id = ev.event_id
            cyc_ver = cycle.version if cycle is not None else ev.event_id
            is_proj = ev.provenance.status in _PROJECTED_CAL_STATUSES
            provs = (ev.provenance,)
            for t in ev.affected_tenors:
                by_tenor[t] = ContractListing(
                    listing_id=f"{prod_id}:{t}",
                    product_id=prod_id,
                    exchange_id=ex_id,
                    tenor=t,
                    first_listing_at=first_list,
                    first_trade_at=first_trade,
                    last_trade_at=None,
                    status=ListingStatus.ACTIVE,
                    listing_rule_id=rule_id,
                    cycle_version=cyc_ver,
                    as_of=cutoff,
                    is_projected=is_proj,
                    provenance=provs,
                )
        elif etype == ListingEventType.CONTRACT_SUSPENSION:
            for t in ev.affected_tenors:
                existing = by_tenor.get(t)
                if existing is not None:
                    by_tenor[t] = replace(existing, status=ListingStatus.SUSPENDED)
        elif etype in _DELISTING_EVENT_TYPES:
            if ev.affected_tenors:
                for t in ev.affected_tenors:
                    existing = by_tenor.get(t)
                    if existing is not None:
                        by_tenor[t] = replace(existing, status=ListingStatus.DELISTED)
            else:
                for t, existing in list(by_tenor.items()):
                    by_tenor[t] = replace(existing, status=ListingStatus.DELISTED)

    if not by_tenor and cycle is not None:
        from .generation import get_listed_contracts
        return get_listed_contracts(cycle, reference_date=reference_date or cutoff.value.date(), as_of=cutoff)
    return tuple(v for v in by_tenor.values() if v.status not in _EXCLUDED_LISTED_STATUSES)


def get_active_contracts_as_of(
    source: ListingLedger | tuple[ListingEvent, ...] | list[ListingEvent],
    as_of: datetime | UTCTimestamp, **options,) -> tuple[ContractListing, ...]:
    items = get_listed_contracts_as_of(source, as_of, **options)
    return tuple(item for item in items if item.status in _ACTIVE_STATUSES)


def reconstruct_contract_chain(source: ListingLedger | tuple[ListingEvent, ...] | list[ListingEvent], as_of: datetime | UTCTimestamp, **options,) -> tuple[Any, ...]:
    """Return ordered tenors active/listed as of ``as_of``."""
    listings = get_listed_contracts_as_of(source, as_of, **options)
    tenors = [item.tenor for item in listings if item.status in _CHAIN_STATUSES]
    tenors.sort(key=_TENOR_SORT_KEY)
    return tuple(tenors)


def compare_cycle_versions(before: ContractCycle, after: ContractCycle) -> dict[str, Any]:
    return {
        "cycle_id": (before.cycle_id, after.cycle_id),
        "versions": (before.version, after.version),
        "added_months": sorted(after.eligible_months - before.eligible_months),
        "removed_months": sorted(before.eligible_months - after.eligible_months),
        "max_prompt_months_changed": (
            before.maximum_prompt_months,
            after.maximum_prompt_months,
        ),
        "exchange_changed": (before.exchange_id, after.exchange_id)
        if before.exchange_id != after.exchange_id
        else None,
        "status_changed": (before.status.value, after.status.value)
        if before.status != after.status
        else None,
    }


__all__ = (
    "ListingEvent",
    "ListingLedger",
    "compare_cycle_versions",
    "get_active_contracts_as_of",
    "get_contract_cycle_as_of",
    "get_listed_contracts_as_of",
    "get_listing_events",
    "get_listing_events_as_of",
    "get_listing_rules_as_of",
    "reconstruct_contract_chain",
)