"""Last notice date (LAST_NOTICE) scheduling and confirmation."""

from __future__ import annotations

from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import InstrumentId, SpecificationVersion
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event, create_scheduled_event
from ..types import LifecycleEvent, LifecycleMetadata

__all__ = (
    "schedule_last_notice",
    "confirm_last_notice",
)


def schedule_last_notice(
    *,
    instrument_id: InstrumentId | str,
    last_notice_date: date,
    calendar_id: str | None = None,
    specification_version: SpecificationVersion | str | None = None,
    metadata: LifecycleMetadata | None = None,
) -> LifecycleEvent:
    """Create the scheduled LAST_NOTICE milestone ending eligible delivery notices."""
    if type(last_notice_date) is not date:
        raise TypeError("last_notice_date must be an exact civil date")
    return create_scheduled_event(
        instrument_id=instrument_id,
        event_type=LifecycleEventType.LAST_NOTICE,
        scheduled_at=last_notice_date,
        effective_at=last_notice_date,
        status=LifecycleEventStatus.SCHEDULED,
        calendar_id=calendar_id,
        specification_version=specification_version,
        metadata=metadata,
    ).to_lifecycle_event()


def confirm_last_notice(
    *,
    instrument_id: InstrumentId | str,
    occurred_date: date,
    source_id: str,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
    specification_version: SpecificationVersion | str | None = None,
    metadata: LifecycleMetadata | None = None,
) -> LifecycleEvent:
    """Confirm passage of the last notice date."""
    if type(occurred_date) is not date:
        raise TypeError("occurred_date must be an exact civil date")
    return create_observed_event(
        instrument_id=instrument_id,
        event_type=LifecycleEventType.LAST_NOTICE,
        occurred_at=occurred_date,
        source_id=source_id,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=specification_version,
        metadata=metadata,
    ).to_lifecycle_event()
