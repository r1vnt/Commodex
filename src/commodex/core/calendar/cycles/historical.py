"""Bitemporal historical contract cycle and listing event reconstruction."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from ..enums import CalendarStatus
from ..exceptions import (
    InvalidCycleError,
    ListingDataUnavailableError,
)
from ..types import CalendarProvenance, UTCTimestamp
from .base import ContractCycle, ContractListing
from .enums import ListingEventType, ListingStatus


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
        object.__setattr__(
            self, "event_type", ListingEventType.from_wire(self.event_type)
        )
        object.__setattr__(self, "affected_tenors", tuple(self.affected_tenors))
        object.__setattr__(self, "supersedes", tuple(self.supersedes))
        for attr in ("published_at", "recorded_at", "effective_at"):
            val = getattr(self, attr)
            if val is not None and not isinstance(val, UTCTimestamp):
                object.__setattr__(self, attr, UTCTimestamp(val))
        if not isinstance(self.provenance, CalendarProvenance):
            raise InvalidCycleError(
                "ListingEvent.provenance must be CalendarProvenance."
            )
        if self.new_eligible_months is not None:
            object.__setattr__(
                self, "new_eligible_months", frozenset(self.new_eligible_months)
            )


@dataclass(frozen=True, slots=True)
class ListingLedger:
    """Immutable append-only bitemporal history of cycles and :class:`ListingEvent` notices."""

    product_id: str
    events: tuple[ListingEvent, ...] = ()

    def append_event(self, event: ListingEvent) -> ListingLedger:
        if not isinstance(event, ListingEvent) or event.product_id != self.product_id:
            raise InvalidCycleError("ListingEvent product_id mismatches ledger.")
        if any(e.event_id == event.event_id for e in self.events):
            raise InvalidCycleError(f"Duplicate ListingEvent {event.event_id!r}.")
        return ListingLedger(self.product_id, (*self.events, event))


def _utc(value: Any) -> UTCTimestamp:
    return value if isinstance(value, UTCTimestamp) else UTCTimestamp(value)


def get_listing_events(
    source: ListingLedger | tuple[ListingEvent, ...] | list[ListingEvent],
    *,
    product_id: str | None = None,
) -> tuple[ListingEvent, ...]:
    events = source.events if isinstance(source, ListingLedger) else tuple(source)
    if product_id is not None:
        events = tuple(e for e in events if e.product_id == product_id)
    return tuple(
        sorted(
            events,
            key=lambda e: (e.effective_at.value, e.recorded_at.value, e.event_id),
        )
    )


def get_listing_events_as_of(
    source: ListingLedger | tuple[ListingEvent, ...] | list[ListingEvent],
    as_of: datetime | UTCTimestamp,
    *,
    product_id: str | None = None,
    recorded_as_of: datetime | UTCTimestamp | None = None,
    include_unpublished: bool = False,
) -> tuple[ListingEvent, ...]:
    """Filter events published and effective on or before ``as_of`` without look-ahead."""
    pub_cut = _utc(as_of)
    rec_cut = _utc(recorded_as_of) if recorded_as_of is not None else pub_cut
    raw = get_listing_events(source, product_id=product_id)
    superseded: set[str] = set()
    visible: list[ListingEvent] = []
    for ev in raw:
        if ev.recorded_at > rec_cut:
            continue
        if ev.published_at is None:
            if not include_unpublished:
                continue
        elif ev.published_at > pub_cut:
            continue
        visible.append(ev)
        superseded.update(ev.supersedes)
    return tuple(ev for ev in visible if ev.event_id not in superseded)


def get_contract_cycle_as_of(
    source: ListingLedger
    | tuple[ListingEvent, ...]
    | list[ListingEvent]
    | ContractCycle,
    as_of: datetime | UTCTimestamp,
    *,
    product_id: str | None = None,
    recorded_as_of: datetime | UTCTimestamp | None = None,
    include_unpublished: bool = False,
) -> ContractCycle:
    """Reconstruct the product :class:`ContractCycle` specification as of ``as_of``."""
    if isinstance(source, ContractCycle):
        cutoff = _utc(as_of)
        if (
            source.provenance.published_at is not None
            and source.provenance.published_at > cutoff
        ):
            raise ListingDataUnavailableError(
                "ContractCycle was published after requested as_of."
            )
        if source.provenance.published_at is None and not include_unpublished:
            raise ListingDataUnavailableError(
                "ContractCycle publication time is unknown."
            )
        return source

    events = get_listing_events_as_of(
        source,
        as_of,
        product_id=product_id,
        recorded_as_of=recorded_as_of,
        include_unpublished=include_unpublished,
    )
    active_cycle: ContractCycle | None = None
    for ev in events:
        if ev.effective_at > _utc(as_of):
            continue
        if ev.cycle is not None:
            active_cycle = ev.cycle
        elif active_cycle is not None:
            if (
                ev.event_type == ListingEventType.CONTRACT_CYCLE_AMENDMENT
                and ev.new_eligible_months is not None
            ):
                active_cycle = replace(
                    active_cycle,
                    eligible_months=ev.new_eligible_months,
                    version=ev.event_id,
                )
            elif (
                ev.event_type
                in {
                    ListingEventType.LISTING_HORIZON_EXTENSION,
                    ListingEventType.LISTING_HORIZON_REDUCTION,
                }
                and ev.new_max_horizon_months is not None
            ):
                active_cycle = replace(
                    active_cycle,
                    maximum_prompt_months=ev.new_max_horizon_months,
                    version=ev.event_id,
                )
            elif (
                ev.event_type == ListingEventType.EXCHANGE_TRANSFER
                and ev.target_exchange_id is not None
            ):
                active_cycle = replace(
                    active_cycle, exchange_id=ev.target_exchange_id, version=ev.event_id
                )
            elif ev.event_type == ListingEventType.PRODUCT_DISCONTINUATION:
                active_cycle = replace(
                    active_cycle, status=CalendarStatus.WITHDRAWN, version=ev.event_id
                )
    if active_cycle is None:
        raise ListingDataUnavailableError(
            f"No ContractCycle existed for {product_id!r} as of {_utc(as_of).isoformat()}."
        )
    return active_cycle


def get_listing_rules_as_of(
    source: Any, as_of: datetime | UTCTimestamp, **options
) -> tuple:
    cycle = get_contract_cycle_as_of(source, as_of, **options)
    return cycle.listing_rules


def get_listed_contracts_as_of(
    source: ListingLedger | tuple[ListingEvent, ...] | list[ListingEvent],
    as_of: datetime | UTCTimestamp,
    *,
    product_id: str | None = None,
    reference_date=None,
    recorded_as_of: datetime | UTCTimestamp | None = None,
    include_unpublished: bool = False,
) -> tuple[ContractListing, ...]:
    """Reconstruct all contracts formally listed (and not delisted) as of ``as_of``."""
    cutoff = _utc(as_of)
    events = get_listing_events_as_of(
        source,
        as_of,
        product_id=product_id,
        recorded_as_of=recorded_as_of,
        include_unpublished=include_unpublished,
    )
    by_tenor: dict[Any, ContractListing] = {}
    cycle: ContractCycle | None = None
    for ev in events:
        if ev.cycle is not None:
            cycle = ev.cycle
        if ev.effective_at > cutoff:
            continue
        if ev.event_type in {
            ListingEventType.INITIAL_CONTRACT_LISTING,
            ListingEventType.ADDITIONAL_MATURITY_LISTING,
            ListingEventType.EXCEPTIONAL_CONTRACT_LISTING,
            ListingEventType.CONTRACT_RESUMPTION,
        }:
            for t in ev.affected_tenors:
                by_tenor[t] = ContractListing(
                    listing_id=f"{ev.product_id}:{t}",
                    product_id=ev.product_id,
                    exchange_id=cycle.exchange_id if cycle else "EXCHANGE.GENERIC",
                    tenor=t,
                    first_listing_at=ev.published_at or ev.effective_at,
                    first_trade_at=ev.effective_at,
                    last_trade_at=None,
                    status=ListingStatus.ACTIVE,
                    listing_rule_id=ev.event_id,
                    cycle_version=cycle.version if cycle else ev.event_id,
                    as_of=cutoff,
                    is_projected=ev.provenance.status
                    in {CalendarStatus.PROJECTED, CalendarStatus.PROVISIONAL},
                    provenance=(ev.provenance,),
                )
        elif ev.event_type == ListingEventType.CONTRACT_SUSPENSION:
            for t in ev.affected_tenors:
                if t in by_tenor:
                    by_tenor[t] = replace(by_tenor[t], status=ListingStatus.SUSPENDED)
        elif ev.event_type in {
            ListingEventType.INDIVIDUAL_MATURITY_DELISTING,
            ListingEventType.PRODUCT_DISCONTINUATION,
        }:
            targets = list(ev.affected_tenors) if ev.affected_tenors else list(by_tenor)
            for t in targets:
                if t in by_tenor:
                    by_tenor[t] = replace(by_tenor[t], status=ListingStatus.DELISTED)

    if not by_tenor and cycle is not None:
        from .generation import get_listed_contracts

        return get_listed_contracts(
            cycle, reference_date=reference_date or cutoff.value.date(), as_of=cutoff
        )
    return tuple(
        v
        for v in by_tenor.values()
        if v.status not in {ListingStatus.DELISTED, ListingStatus.WITHDRAWN}
    )


def get_active_contracts_as_of(
    source: ListingLedger | tuple[ListingEvent, ...] | list[ListingEvent],
    as_of: datetime | UTCTimestamp,
    **options,
) -> tuple[ContractListing, ...]:
    items = get_listed_contracts_as_of(source, as_of, **options)
    return tuple(
        item
        for item in items
        if item.status in {ListingStatus.ACTIVE, ListingStatus.TRADABLE}
    )


def reconstruct_contract_chain(
    source: ListingLedger | tuple[ListingEvent, ...] | list[ListingEvent],
    as_of: datetime | UTCTimestamp,
    **options,
) -> tuple[Any, ...]:
    """Return ordered tenors active/listed as of ``as_of``."""
    from functools import cmp_to_key

    from ..tenors import compare_tenors

    listings = get_listed_contracts_as_of(source, as_of, **options)
    tenors = [
        item.tenor
        for item in listings
        if item.status
        in {ListingStatus.LISTED, ListingStatus.ACTIVE, ListingStatus.TRADABLE}
    ]
    tenors.sort(key=cmp_to_key(compare_tenors))
    return tuple(tenors)


def compare_cycle_versions(
    before: ContractCycle, after: ContractCycle
) -> dict[str, Any]:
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
