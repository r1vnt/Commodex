"""Delisting: removal of an instrument from trading."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from .listing import ListingActionResult
from .types import ListingRecord, ListingStatus

__all__ = ("delist_instrument",)


def delist_instrument(
    record: ListingRecord,
    *,
    delisted_date: date,
    reason: str,
    source_id: str,
    is_natural_expiry: bool = False,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> ListingActionResult:
    """Remove an instrument from trading and record its delisting event."""
    if not isinstance(record, ListingRecord):
        raise TypeError("record must be a ListingRecord")
    if type(delisted_date) is not date:
        raise TypeError("delisted_date must be an exact civil date")
    if record.first_trade_date is not None and delisted_date < record.first_trade_date:
        raise ValueError("delisted_date cannot precede first_trade_date")
    src = _text(source_id, "source_id")
    cleaned_reason = _text(reason, "reason")

    updated = replace(
        record,
        status=ListingStatus.DELISTED,
        delisting_date=delisted_date,
        source_id=src,
    )
    ev_type = (
        LifecycleEventType.NATURAL_TERMINATION if is_natural_expiry else LifecycleEventType.CANCELLATION
    )
    event = create_observed_event(
        instrument_id=record.instrument_id,
        event_type=ev_type,
        occurred_at=delisted_date,
        source_id=src,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=record.specification_version,
        metadata=record.metadata,
        payload={"listing_id": str(record.listing_id), "action": "delisting", "reason": cleaned_reason},
    ).to_lifecycle_event()
    return ListingActionResult(record=updated, event=event)
