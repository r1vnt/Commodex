"""Explicit recurring event schedules (daily variation, periodic fixings, monthly nominations).

Models recurring processes cleanly without introducing cyclic dependencies into
event dependency DAGs. Business-day filtering delegates to Core Calendar when a
calendar is supplied.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum

from ....core.calendar.business_days import BusinessDayCalendar, business_date_range
from ....core.calendar.types import CalendarDefinition, DateRange, YearMonth
from ...specifications.identifiers import InstrumentId, _text
from ..enums import LifecycleEventStatus, LifecycleEventType, LifecycleTriggerType
from .identifiers import make_event_id
from .types import ScheduledEvent

__all__ = (
    "RecurrenceFrequency",
    "RecurrenceRule",
    "expand_recurrence_dates",
    "generate_recurring_events",
)


class RecurrenceFrequency(StrEnum):
    """Supported contractual recurrence cadences."""

    DAILY = "daily"
    BUSINESS_DAILY = "business_daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    SEMI_ANNUAL = "semi_annual"
    ANNUAL = "annual"


@dataclass(frozen=True, slots=True)
class RecurrenceRule:
    """Declarative recurrence rule for repeated contractual lifecycle events."""

    rule_id: str
    event_type: LifecycleEventType
    frequency: RecurrenceFrequency
    interval: int = 1
    calendar_id: str | None = None
    day_of_month: int | None = None
    max_occurrences: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "rule_id", _text(self.rule_id, "rule_id"))
        object.__setattr__(self, "event_type", LifecycleEventType(self.event_type))
        object.__setattr__(self, "frequency", RecurrenceFrequency(self.frequency))
        if isinstance(self.interval, bool) or not isinstance(self.interval, int) or self.interval < 1:
            raise ValueError("interval must be a positive integer")
        if self.calendar_id is not None:
            object.__setattr__(self, "calendar_id", _text(self.calendar_id, "calendar_id"))
        if self.day_of_month is not None:
            if isinstance(self.day_of_month, bool) or not isinstance(self.day_of_month, int) or not (1 <= self.day_of_month <= 31):
                raise ValueError("day_of_month must be in 1..31")
        if self.max_occurrences is not None:
            if isinstance(self.max_occurrences, bool) or not isinstance(self.max_occurrences, int) or self.max_occurrences < 1:
                raise ValueError("max_occurrences must be a positive integer")


def _month_day(year: int, month: int, target_day: int) -> date:
    ym = YearMonth(year, month)
    clamped = min(target_day, ym.last_calendar_day.day)
    return date(year, month, clamped)


def expand_recurrence_dates(
    rule: RecurrenceRule,
    *,
    start_date: date,
    end_date: date,
    calendar: CalendarDefinition | BusinessDayCalendar | None = None,
) -> tuple[date, ...]:
    """Expand ``rule`` over inclusive ``[start_date, end_date]`` using Core Calendar for business days."""
    if type(start_date) is not date or type(end_date) is not date:
        raise TypeError("start_date and end_date must be exact civil dates")
    if end_date < start_date:
        raise ValueError("end_date cannot precede start_date")

    dates: list[date] = []
    if rule.frequency is RecurrenceFrequency.BUSINESS_DAILY:
        if calendar is None:
            raise ValueError("BUSINESS_DAILY recurrence requires a Core Calendar instance")
        biz = business_date_range(DateRange(start_date, end_date + timedelta(days=1)), calendar=calendar)
        dates = list(biz[:: rule.interval])
    elif rule.frequency is RecurrenceFrequency.DAILY:
        cur = start_date
        step = timedelta(days=rule.interval)
        while cur <= end_date:
            dates.append(cur)
            cur += step
    elif rule.frequency is RecurrenceFrequency.WEEKLY:
        cur = start_date
        step = timedelta(weeks=rule.interval)
        while cur <= end_date:
            dates.append(cur)
            cur += step
    else:
        month_step = {
            RecurrenceFrequency.MONTHLY: 1,
            RecurrenceFrequency.QUARTERLY: 3,
            RecurrenceFrequency.SEMI_ANNUAL: 6,
            RecurrenceFrequency.ANNUAL: 12,
        }[rule.frequency] * rule.interval
        target_day = rule.day_of_month if rule.day_of_month is not None else start_date.day
        ym = YearMonth(start_date.year, start_date.month)
        while True:
            candidate = _month_day(ym.year, ym.month, target_day)
            if candidate > end_date:
                break
            if candidate >= start_date:
                dates.append(candidate)
            ym = ym.shift_months(month_step)

    if rule.max_occurrences is not None:
        dates = dates[: rule.max_occurrences]
    return tuple(dates)


def generate_recurring_events(
    rule: RecurrenceRule,
    *,
    instrument_id: InstrumentId | str,
    start_date: date,
    end_date: date,
    calendar: CalendarDefinition | BusinessDayCalendar | None = None,
) -> tuple[ScheduledEvent, ...]:
    """Materialise date-only :class:`ScheduledEvent` records for each expanded recurrence date."""
    inst = InstrumentId(instrument_id)
    dates = expand_recurrence_dates(rule, start_date=start_date, end_date=end_date, calendar=calendar)
    out: list[ScheduledEvent] = []
    for idx, dt in enumerate(dates):
        eid = make_event_id(inst, rule.event_type, discriminator=f"{dt.isoformat()}:{idx}")
        out.append(
            ScheduledEvent(
                event_id=eid,
                instrument_id=inst,
                event_type=rule.event_type,
                scheduled_at=dt,
                status=LifecycleEventStatus.SCHEDULED,
                trigger_type=LifecycleTriggerType.RECURRING,
                calendar_id=rule.calendar_id,
                rule_id=rule.rule_id,
                sequence_number=idx,
                payload={"recurrence_index": idx, "recurrence_frequency": rule.frequency.value},
            )
        )
    return tuple(out)
