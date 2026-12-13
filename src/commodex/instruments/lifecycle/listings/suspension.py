"""Temporary trading suspension of a confirmed listed instrument."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from ..types import LifecycleEvent, TemporalPoint
from .types import ListingRecord, ListingStatus

__all__ = (
    "SuspensionResult",
    "suspend_listing",
)


@dataclass(frozen=True, slots=True)
class SuspensionResult:
    """Updated suspended :class:`ListingRecord` and emitted ``SUSPENSION`` event."""

    record: ListingRecord
    event: LifecycleEvent
    reason: str
    expected_resumption_at: TemporalPoint | None = None


def suspend_listing(
    record: ListingRecord,
    *,
    suspended_at: TemporalPoint | datetime,
    reason: str,
    source_id: str,
    expected_resumption_at: TemporalPoint | datetime | None = None,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> SuspensionResult:
    """Temporarily suspend trading of a confirmed listed instrument."""
    if not isinstance(record, ListingRecord):
        raise TypeError("record must be a ListingRecord")
    if not record.is_confirmed or record.status in {ListingStatus.PROJECTED, ListingStatus.DELISTED, ListingStatus.REPLACED}:
        raise ValueError(f"Cannot suspend listing {record.listing_id!r} in status {record.status.value!r}")
    cleaned_reason = _text(reason, "reason")
    src = _text(source_id, "source_id")
    updated = replace(record, status=ListingStatus.SUSPENDED, source_id=src)
    event = create_observed_event(
        instrument_id=record.instrument_id,
        event_type=LifecycleEventType.SUSPENSION,
        occurred_at=suspended_at,
        source_id=src,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=record.specification_version,
        metadata=record.metadata,
        payload={"listing_id": str(record.listing_id), "reason": cleaned_reason},
    ).to_lifecycle_event()
    return SuspensionResult(
        record=updated,
        event=event,
        reason=cleaned_reason,
        expected_resumption_at=expected_resumption_at,  # type: ignore[arg-type]
    )
