"""Recurring schedule generation built on Core Calendar and events.recurrence."""

from __future__ import annotations

from datetime import date, datetime

from ....core.calendar.business_days import BusinessDayCalendar
from ....core.calendar.types import CalendarDefinition, UTCTimestamp
from ...specifications.identifiers import InstrumentId, SpecificationVersion
from ..events.recurrence import RecurrenceRule, generate_recurring_events
from ..types import LifecycleId, LifecycleMetadata, LifecycleSchedule

__all__ = ("generate_recurring_schedule",)


def generate_recurring_schedule(
    rule: RecurrenceRule,
    *,
    schedule_id: str,
    lifecycle_id: LifecycleId | str,
    instrument_id: InstrumentId | str,
    start_date: date,
    end_date: date,
    calendar: CalendarDefinition | BusinessDayCalendar | None = None,
    as_of: datetime | UTCTimestamp | None = None,
    specification_version: SpecificationVersion | str | None = None,
    metadata: LifecycleMetadata | None = None,
) -> LifecycleSchedule:
    """Materialise a recurring event rule (daily settlement, periodic fixing, etc.) into a :class:`LifecycleSchedule`."""
    typed_events = generate_recurring_events(
        rule,
        instrument_id=instrument_id,
        start_date=start_date,
        end_date=end_date,
        calendar=calendar,
    )
    cal_versions: dict[str, str] = {}
    if isinstance(calendar, CalendarDefinition):
        cal_versions[calendar.calendar_id] = calendar.version
    return LifecycleSchedule(
        schedule_id=schedule_id,
        lifecycle_id=LifecycleId(lifecycle_id),
        instrument_id=InstrumentId(instrument_id),
        events=tuple(e.to_lifecycle_event() for e in typed_events),
        as_of=as_of,  # type: ignore[arg-type]
        specification_version=SpecificationVersion(specification_version) if specification_version else None,
        calendar_versions=cal_versions,
        metadata=metadata,
    )
