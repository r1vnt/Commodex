"""Construction of time-sensitive contractual lifecycle deadlines."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from ....core.calendar.business_days import BusinessDayCalendar, offset_business_days
from ....core.calendar.types import CalendarDefinition, UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import CutoffType, LifecycleEventType
from ..types import LifecycleDeadline, LifecycleEvent, TemporalPoint, _opt_text
from .anchors import OffsetUnit

__all__ = (
    "DeadlineRule",
    "build_schedule_deadlines",
)


@dataclass(frozen=True, slots=True)
class DeadlineRule:
    """Declarative cutoff/deadline anchored to a generated lifecycle event."""

    deadline_id: str
    event_type: LifecycleEventType
    offset_days: int = 0
    offset_unit: OffsetUnit = OffsetUnit.BUSINESS_DAYS
    cutoff_time: time | None = None
    timezone: str | None = None
    cutoff_type: CutoffType = CutoffType.DATE_ONLY
    calendar_id: str | None = None
    grace_period: timedelta | None = None
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "deadline_id", _text(self.deadline_id, "deadline_id"))
        object.__setattr__(self, "event_type", LifecycleEventType(self.event_type))
        if isinstance(self.offset_days, bool) or not isinstance(self.offset_days, int):
            raise TypeError("offset_days must be an int")
        object.__setattr__(self, "offset_unit", OffsetUnit(self.offset_unit))
        if self.cutoff_time is not None and (type(self.cutoff_time) is not time or self.cutoff_time.tzinfo is not None):
            raise ValueError("cutoff_time must be a naive wall-clock datetime.time")
        object.__setattr__(self, "timezone", _opt_text(self.timezone, "timezone"))
        if self.cutoff_time is not None and self.timezone is None:
            raise ValueError("cutoff_time requires an explicit IANA timezone")
        object.__setattr__(self, "cutoff_type", CutoffType(self.cutoff_type))
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))


def build_schedule_deadlines(
    events: Iterable[LifecycleEvent],
    rules: Iterable[DeadlineRule],
    *,
    calendars: Mapping[str, CalendarDefinition | BusinessDayCalendar] | None = None,
) -> tuple[LifecycleDeadline, ...]:
    """Derive :class:`LifecycleDeadline` objects from generated events and deadline rules."""
    cal_map = calendars or {}
    by_type: dict[LifecycleEventType, list[LifecycleEvent]] = {}
    for ev in events:
        if isinstance(ev.event_type, LifecycleEventType):
            by_type.setdefault(ev.event_type, []).append(ev)

    deadlines: list[LifecycleDeadline] = []
    for rule in rules:
        matches = by_type.get(rule.event_type)
        if not matches:
            continue
        ev = matches[-1]
        pt = ev.primary_time
        if pt is None:
            continue
        base_day = pt if type(pt) is date else pt.value.date()
        if rule.offset_days != 0:
            if rule.offset_unit is OffsetUnit.BUSINESS_DAYS:
                cal = cal_map.get(rule.calendar_id) if rule.calendar_id else None
                if cal is None:
                    raise ValueError(
                        f"DeadlineRule {rule.deadline_id!r} with business-day offset requires calendar {rule.calendar_id!r}"
                    )
                target_day = offset_business_days(base_day, rule.offset_days, cal)
            else:
                target_day = base_day + timedelta(days=rule.offset_days)
        else:
            target_day = base_day

        if rule.cutoff_time is not None:
            assert rule.timezone is not None
            tz = ZoneInfo(rule.timezone)
            local_dt = datetime(
                target_day.year,
                target_day.month,
                target_day.day,
                rule.cutoff_time.hour,
                rule.cutoff_time.minute,
                rule.cutoff_time.second,
                rule.cutoff_time.microsecond,
                tzinfo=tz,
            )
            deadline_point: TemporalPoint = UTCTimestamp(local_dt)
        else:
            deadline_point = target_day

        deadlines.append(
            LifecycleDeadline(
                deadline_id=rule.deadline_id,
                event_id=ev.event_id,
                deadline_at=deadline_point,
                cutoff_type=rule.cutoff_type,
                timezone=rule.timezone,
                calendar_id=rule.calendar_id,
                grace_period=rule.grace_period,
                description=rule.description,
            )
        )
    return tuple(deadlines)
