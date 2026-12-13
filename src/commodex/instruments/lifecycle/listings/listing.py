"""Contract listing projection and exchange-confirmed listing creation."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp, YearMonth
from ...specifications.identifiers import (
    InstrumentId,
    ProductId,
    SpecificationVersion,
    VenueId,
    _text,
)
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event, create_scheduled_event
from ..types import LifecycleEvent, LifecycleMetadata
from .types import ListingId, ListingKind, ListingRecord, ListingStatus

__all__ = (
    "ListingActionResult",
    "project_listing",
    "confirm_listing",
)


@dataclass(frozen=True, slots=True)
class ListingActionResult:
    """Pair of updated immutable :class:`ListingRecord` and corresponding :class:`LifecycleEvent`."""

    record: ListingRecord
    event: LifecycleEvent


def project_listing(
    *,
    instrument_id: InstrumentId | str,
    product_id: ProductId | str,
    projected_listing_date: date,
    listing_id: ListingId | str | None = None,
    venue_id: VenueId | str | None = None,
    listing_kind: ListingKind = ListingKind.STANDARD,
    first_trade_date: date | None = None,
    contract_month: YearMonth | None = None,
    prompt_date: date | None = None,
    season_label: str | None = None,
    underlying_instrument_id: InstrumentId | str | None = None,
    strike: Decimal | int | None = None,
    specification_version: SpecificationVersion | str | None = None,
    calendar_id: str | None = None,
    rule_id: str | None = None,
    metadata: LifecycleMetadata | None = None,
) -> ListingActionResult:
    """Create a PROJECTED (unconfirmed) contract listing and its scheduled listing event."""
    inst = InstrumentId(instrument_id)
    lid = ListingId(listing_id) if listing_id is not None else ListingId(f"LIST:{inst}")
    record = ListingRecord(
        listing_id=lid,
        instrument_id=inst,
        product_id=ProductId(product_id),
        venue_id=VenueId(venue_id) if venue_id is not None else None,
        listing_kind=listing_kind,
        status=ListingStatus.PROJECTED,
        is_confirmed=False,
        projected_listing_date=projected_listing_date,
        first_trade_date=first_trade_date,
        contract_month=contract_month,
        prompt_date=prompt_date,
        season_label=season_label,
        underlying_instrument_id=InstrumentId(underlying_instrument_id) if underlying_instrument_id else None,
        strike=strike,  # type: ignore[arg-type]
        specification_version=SpecificationVersion(specification_version) if specification_version else None,
        metadata=metadata,
    )
    event = create_scheduled_event(
        instrument_id=inst,
        event_type=LifecycleEventType.LISTING,
        scheduled_at=projected_listing_date,
        status=LifecycleEventStatus.PROJECTED,
        calendar_id=calendar_id,
        rule_id=rule_id,
        specification_version=specification_version,
        metadata=metadata,
        payload={"listing_id": str(lid), "listing_kind": listing_kind.value, "is_confirmed": False},
    ).to_lifecycle_event()
    return ListingActionResult(record=record, event=event)


def confirm_listing(
    record: ListingRecord,
    *,
    confirmed_listing_date: date,
    source_id: str,
    first_trade_date: date | None = None,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
    confirmed_by: str | None = None,
) -> ListingActionResult:
    """Confirm that an exchange/venue has actually listed ``record`` (creates ObservedEvent)."""
    if not isinstance(record, ListingRecord):
        raise TypeError("record must be a ListingRecord")
    if record.status in {ListingStatus.DELISTED, ListingStatus.DISCONTINUED, ListingStatus.REPLACED}:
        raise ValueError(f"Cannot confirm listing in terminal status {record.status.value!r}")
    src = _text(source_id, "source_id")
    ftd = first_trade_date if first_trade_date is not None else record.first_trade_date
    if ftd is not None and ftd < confirmed_listing_date:
        raise ValueError("first_trade_date cannot precede confirmed_listing_date")

    updated = replace(
        record,
        status=ListingStatus.LISTED_CONFIRMED,
        is_confirmed=True,
        confirmed_listing_date=confirmed_listing_date,
        first_trade_date=ftd,
        source_id=src,
        published_at=published_at if published_at is not None else record.published_at,
        recorded_at=recorded_at if recorded_at is not None else record.recorded_at,
    )
    event = create_observed_event(
        instrument_id=record.instrument_id,
        event_type=LifecycleEventType.LISTING,
        occurred_at=confirmed_listing_date,
        source_id=src,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        confirmed_by=confirmed_by,
        specification_version=record.specification_version,
        metadata=record.metadata,
        payload={"listing_id": str(record.listing_id), "is_confirmed": True},
    ).to_lifecycle_event()
    return ListingActionResult(record=updated, event=event)
