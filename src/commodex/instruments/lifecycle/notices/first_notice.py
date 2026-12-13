"""First notice date (FIRST_NOTICE) scheduling and confirmation."""

from __future__ import annotations

from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import InstrumentId, SpecificationVersion
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event, create_scheduled_event
from ..types import LifecycleEvent, LifecycleMetadata

__all__ = (
    "schedule_first_notice",
    "confirm_first_notice",
)


def schedule_first_notice(
    *,
    instrument_id: InstrumentId | str,
    first_notice_date: date,
    calendar_id: str | None = None,
    specification_version: SpecificationVersion | str | None = None,
    metadata: LifecycleMetadata | None = None,
) -> LifecycleEvent:
    """Create the scheduled FIRST_NOTICE milestone commencing eligible delivery notices."""
    if type(first_notice_date) is not date:
        raise TypeError("first_notice_date must be an exact civil date")
    return create_scheduled_event(
        instrument_id=instrument_id,
        event_type=LifecycleEventType.FIRST_NOTICE,
        scheduled_at=first_notice_date,
        effective_at=first_notice_date,
        status=LifecycleEventStatus.SCHEDULED,
        calendar_id=calendar_id,
        specification_version=specification_version,
        metadata=metadata,
    ).to_lifecycle_event()


def confirm_first_notice(
    *,
    instrument_id: InstrumentId | str,
    occurred_date: date,
    source_id: str,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
    specification_version: SpecificationVersion | str | None = None,
    metadata: LifecycleMetadata | None = None,
) -> LifecycleEvent:
    """Confirm commencement of the first notice period."""
    if type(occurred_date) is not date:
        raise TypeError("occurred_date must be an exact civil date")
    return create_observed_event(
        instrument_id=instrument_id,
        event_type=LifecycleEventType.FIRST_NOTICE,
        occurred_at=occurred_date,
        source_id=source_id,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=specification_version,
        metadata=metadata,
    ).to_lifecycle_event()
