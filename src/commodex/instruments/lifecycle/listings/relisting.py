"""Relisting / resumption of a previously suspended, withdrawn, or delisted instrument."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from ..types import TemporalPoint
from .listing import ListingActionResult
from .types import ListingRecord, ListingStatus

__all__ = ("relist_instrument",)


def relist_instrument(
    record: ListingRecord,
    *,
    relisted_at: TemporalPoint | datetime,
    source_id: str,
    reason: str = "Relisting restored",
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> ListingActionResult:
    """Restore a previously suspended, withdrawn, or delisted instrument to ``RELISTED`` status."""
    if not isinstance(record, ListingRecord):
        raise TypeError("record must be a ListingRecord")
    if record.status not in {ListingStatus.SUSPENDED, ListingStatus.WITHDRAWN, ListingStatus.DELISTED}:
        raise ValueError(
            f"Only SUSPENDED, WITHDRAWN, or DELISTED listings can be relisted (got {record.status.value!r})"
        )
    src = _text(source_id, "source_id")
    updated = replace(
        record,
        status=ListingStatus.RELISTED,
        is_confirmed=True,
        delisting_date=None,
        source_id=src,
    )
    event = create_observed_event(
        instrument_id=record.instrument_id,
        event_type=LifecycleEventType.RESUMPTION,
        occurred_at=relisted_at,
        source_id=src,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=record.specification_version,
        metadata=record.metadata,
        payload={"listing_id": str(record.listing_id), "reason": reason},
    ).to_lifecycle_event()
    return ListingActionResult(record=updated, event=event)
