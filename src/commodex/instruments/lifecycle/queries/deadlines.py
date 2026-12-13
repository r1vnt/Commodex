"""Deadline and time-to-milestone queries with explicit status and counting convention (Section 23.2)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from ....core.calendar.business_days import BusinessDayCalendar, business_date_range
from ....core.calendar.types import CalendarDefinition, DateRange, UTCTimestamp
from ....core.conventions.day_count import (
    DayCountConvention,
    year_fraction as core_year_fraction,
)
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..types import LifecycleDeadline, LifecycleEvent, TemporalPoint, _temporal_point
from .dates import get_event_date_info
from .events import (
    LifecycleEventSource,
    _compare_points,
    event_reference_point,
    extract_events,
)

__all__ = (
    "TimeToMilestoneResult",
    "DeadlineQueryRecord",
    "get_next_event",
    "get_upcoming_events",
    "get_upcoming_deadlines",
    "get_missed_deadlines",
    "get_time_to_milestone",
    "get_time_to_expiry",
    "get_time_to_last_trade",
    "get_time_to_first_notice",
    "get_time_to_delivery",
    "get_time_to_settlement",
)

_TERMINAL_OR_DONE_STATUSES: frozenset[str] = frozenset(
    {
        LifecycleEventStatus.OCCURRED.value,
        LifecycleEventStatus.COMPLETED.value,
        LifecycleEventStatus.CANCELLED.value,
        LifecycleEventStatus.SUPERSEDED.value,
        LifecycleEventStatus.NOT_APPLICABLE.value,
    }
)


@dataclass(frozen=True, slots=True, kw_only=True)
class TimeToMilestoneResult:
    """Duration and day-count metrics until a lifecycle milestone, with explicit status & convention."""

    milestone: LifecycleEventType
    target_at: TemporalPoint
    as_of: TemporalPoint
    duration: timedelta | None
    calendar_days: int
    business_days: int | None
    year_fraction: Decimal | None
    event_status: LifecycleEventStatus | None
    counting_convention: str
    is_past: bool
    event_id: str | None = None
    calendar_id: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class DeadlineQueryRecord:
    """Structured upcoming or missed contractual deadline record."""

    event_id: str
    instrument_id: str
    event_type: str
    deadline: LifecycleDeadline
    event_status: LifecycleEventStatus | None
    time_remaining: timedelta | None
    is_missed: bool


def _to_day(pt: TemporalPoint) -> date:
    return pt if type(pt) is date else pt.value.date()


def _duration_between(start: TemporalPoint, end: TemporalPoint) -> timedelta | None:
    if type(start) is date and type(end) is date:
        return timedelta(days=(end - start).days)
    if isinstance(start, UTCTimestamp) and isinstance(end, UTCTimestamp):
        return end.value - start.value
    return None


def _count_business_days(
    start_day: date,
    end_day: date,
    calendar: CalendarDefinition | BusinessDayCalendar,
) -> int:
    if start_day == end_day:
        return 0
    if start_day < end_day:
        # Exclude start_day, include end_day via half-open [start_day + 1, end_day + 1)
        return len(
            tuple(
                business_date_range(
                    DateRange(start_day + timedelta(days=1), end_day + timedelta(days=1)),
                    calendar=calendar,
                )
            )
        )
    return -len(
        tuple(
            business_date_range(
                DateRange(end_day + timedelta(days=1), start_day + timedelta(days=1)),
                calendar=calendar,
            )
        )
    )


def get_next_event(
    source: LifecycleEventSource,
    *,
    as_of: date | datetime | UTCTimestamp,
    event_types: Iterable[LifecycleEventType | str] | None = None,
    include_at_as_of: bool = True,
) -> LifecycleEvent | None:
    """Return the earliest upcoming active lifecycle event on or after ``as_of``."""
    upcoming = get_upcoming_events(
        source,
        as_of=as_of,
        event_types=event_types,
        include_at_as_of=include_at_as_of,
        limit=1,
    )
    return upcoming[0] if upcoming else None


def get_upcoming_events(
    source: LifecycleEventSource,
    *,
    as_of: date | datetime | UTCTimestamp,
    horizon: timedelta | None = None,
    event_types: Iterable[LifecycleEventType | str] | None = None,
    include_at_as_of: bool = True,
    limit: int | None = None,
) -> tuple[LifecycleEvent, ...]:
    """Return chronologically ordered upcoming active events on or after ``as_of``."""
    ref = _temporal_point(as_of, "as_of")
    assert ref is not None
    allowed_types = (
        {LifecycleEventType(t).value for t in event_types}
        if event_types is not None
        else None
    )
    horizon_end: TemporalPoint | None = None
    if horizon is not None:
        if not isinstance(horizon, timedelta) or horizon < timedelta(0):
            raise ValueError("horizon must be a non-negative timedelta")
        if type(ref) is date:
            horizon_end = ref + timedelta(days=horizon.days)
        else:
            horizon_end = UTCTimestamp(ref.value + horizon)

    candidates: list[tuple[TemporalPoint, LifecycleEvent]] = []
    for ev in extract_events(source):
        if str(ev.status) in _TERMINAL_OR_DONE_STATUSES:
            continue
        if allowed_types is not None and str(ev.event_type) not in allowed_types:
            continue
        pt = event_reference_point(ev, prefer_occurred=False)
        if pt is None:
            continue
        cmp_ref = _compare_points(pt, ref)
        if cmp_ref < 0 or (not include_at_as_of and cmp_ref == 0):
            continue
        if horizon_end is not None and _compare_points(pt, horizon_end) > 0:
            continue
        candidates.append((pt, ev))

    candidates.sort(
        key=lambda item: (
            _to_day(item[0]),
            item[0].value if isinstance(item[0], UTCTimestamp) else datetime.min,
            str(item[1].event_id),
        )
    )
    ordered = tuple(ev for _, ev in candidates)
    return ordered[:limit] if limit is not None else ordered


def _extract_deadline(ev: LifecycleEvent) -> LifecycleDeadline | None:
    if ev.deadline is not None:
        return ev.deadline
    if str(ev.event_type) in {
        LifecycleEventType.NOMINATION_DEADLINE.value,
        LifecycleEventType.EXERCISE_DEADLINE.value,
        LifecycleEventType.PAYMENT_DUE.value,
        LifecycleEventType.LAST_TRADE.value,
        LifecycleEventType.LAST_NOTICE.value,
    }:
        pt = event_reference_point(ev, prefer_occurred=False)
        if pt is not None:
            return LifecycleDeadline(
                deadline_id=f"DL:{ev.event_id}",
                deadline_at=pt,
                calendar_id=ev.calendar_id,
            )
    return None


def _deadline_is_missed(dl: LifecycleDeadline, ref: TemporalPoint) -> bool:
    if type(ref) is type(dl.deadline_at):
        return dl.is_past(ref)
    return _to_day(ref) > _to_day(dl.deadline_at)


def get_upcoming_deadlines(
    source: LifecycleEventSource,
    *,
    as_of: date | datetime | UTCTimestamp,
    horizon: timedelta | None = None,
) -> tuple[DeadlineQueryRecord, ...]:
    """Return all active un-missed deadlines on or after ``as_of`` (optionally within ``horizon``)."""
    ref = _temporal_point(as_of, "as_of")
    assert ref is not None
    horizon_end: TemporalPoint | None = None
    if horizon is not None:
        if not isinstance(horizon, timedelta) or horizon < timedelta(0):
            raise ValueError("horizon must be a non-negative timedelta")
        horizon_end = (
            ref + timedelta(days=horizon.days)
            if type(ref) is date
            else UTCTimestamp(ref.value + horizon)
        )

    out: list[DeadlineQueryRecord] = []
    for ev in extract_events(source):
        if str(ev.status) in _TERMINAL_OR_DONE_STATUSES:
            continue
        dl = _extract_deadline(ev)
        if dl is None or _deadline_is_missed(dl, ref):
            continue
        if horizon_end is not None and _compare_points(dl.deadline_at, horizon_end) > 0:
            continue
        try:
            st: LifecycleEventStatus | None = LifecycleEventStatus(ev.status)
        except ValueError:
            st = None
        out.append(
            DeadlineQueryRecord(
                event_id=str(ev.event_id),
                instrument_id=str(ev.instrument_id),
                event_type=str(ev.event_type),
                deadline=dl,
                event_status=st,
                time_remaining=_duration_between(ref, dl.deadline_at),
                is_missed=False,
            )
        )
    out.sort(key=lambda r: (_to_day(r.deadline.deadline_at), r.event_id))
    return tuple(out)


def get_missed_deadlines(
    source: LifecycleEventSource,
    *,
    as_of: date | datetime | UTCTimestamp,
) -> tuple[DeadlineQueryRecord, ...]:
    """Return active deadlines whose cutoff passed before ``as_of`` without completion."""
    ref = _temporal_point(as_of, "as_of")
    assert ref is not None
    out: list[DeadlineQueryRecord] = []
    for ev in extract_events(source):
        if str(ev.status) in _TERMINAL_OR_DONE_STATUSES:
            continue
        dl = _extract_deadline(ev)
        if dl is None or not _deadline_is_missed(dl, ref):
            continue
        try:
            st: LifecycleEventStatus | None = LifecycleEventStatus(ev.status)
        except ValueError:
            st = None
        out.append(
            DeadlineQueryRecord(
                event_id=str(ev.event_id),
                instrument_id=str(ev.instrument_id),
                event_type=str(ev.event_type),
                deadline=dl,
                event_status=st,
                time_remaining=_duration_between(ref, dl.deadline_at),
                is_missed=True,
            )
        )
    out.sort(key=lambda r: (_to_day(r.deadline.deadline_at), r.event_id))
    return tuple(out)


def get_time_to_milestone(
    source: LifecycleEventSource,
    milestone: LifecycleEventType | str,
    *,
    as_of: date | datetime | UTCTimestamp,
    fallback_milestones: Iterable[LifecycleEventType | str] = (),
    calendar: CalendarDefinition | BusinessDayCalendar | None = None,
    day_count_convention: DayCountConvention | str | None = None,
    counting_convention: str | None = None,
    prefer_latest: bool = False,
) -> TimeToMilestoneResult:
    """Compute time remaining to a lifecycle milestone delegating to Core Calendar and DayCount."""
    ref = _temporal_point(as_of, "as_of")
    assert ref is not None

    search_order = (LifecycleEventType(milestone), *(LifecycleEventType(m) for m in fallback_milestones))
    info = None
    for candidate in search_order:
        probe = get_event_date_info(source, candidate, prefer_occurred=True, prefer_latest=prefer_latest)
        if probe.value is not None:
            info = probe
            break

    if info is None or info.value is None:
        raise LookupError(f"No lifecycle event found for milestone {LifecycleEventType(milestone).value!r}")

    target = info.value
    ref_day = _to_day(ref)
    target_day = _to_day(target)
    cal_days = (target_day - ref_day).days
    dur = _duration_between(ref, target)
    is_past = (_compare_points(target, ref) < 0)

    bus_days = (
        _count_business_days(ref_day, target_day, calendar)
        if calendar is not None
        else None
    )

    yf: Decimal | None = None
    eff_conv_label = counting_convention
    if day_count_convention is not None:
        yf = core_year_fraction(ref_day, target_day, convention=day_count_convention)
        if eff_conv_label is None:
            eff_conv_label = (
                day_count_convention
                if isinstance(day_count_convention, str)
                else str(getattr(day_count_convention, "name", day_count_convention))
            )
    elif eff_conv_label is None:
        eff_conv_label = "business_days" if calendar is not None else "actual_calendar"

    return TimeToMilestoneResult(
        milestone=info.event_type,
        target_at=target,
        as_of=ref,
        duration=dur,
        calendar_days=cal_days,
        business_days=bus_days,
        year_fraction=yf,
        event_status=info.status,
        counting_convention=eff_conv_label,
        is_past=is_past,
        event_id=info.event_id,
        calendar_id=info.calendar_id,
    )


def get_time_to_expiry(
    source: LifecycleEventSource,
    *,
    as_of: date | datetime | UTCTimestamp,
    calendar: CalendarDefinition | BusinessDayCalendar | None = None,
    day_count_convention: DayCountConvention | str | None = None,
    counting_convention: str | None = None,
) -> TimeToMilestoneResult:
    """Compute time to contractual expiry (falling back to maturity/prompt date if absent)."""
    return get_time_to_milestone(
        source,
        LifecycleEventType.EXPIRY,
        fallback_milestones=(LifecycleEventType.MATURITY, LifecycleEventType.PROMPT_DATE),
        as_of=as_of,
        calendar=calendar,
        day_count_convention=day_count_convention,
        counting_convention=counting_convention,
        prefer_latest=True,
    )


def get_time_to_last_trade(
    source: LifecycleEventSource,
    *,
    as_of: date | datetime | UTCTimestamp,
    calendar: CalendarDefinition | BusinessDayCalendar | None = None,
    day_count_convention: DayCountConvention | str | None = None,
    counting_convention: str | None = None,
) -> TimeToMilestoneResult:
    return get_time_to_milestone(
        source,
        LifecycleEventType.LAST_TRADE,
        as_of=as_of,
        calendar=calendar,
        day_count_convention=day_count_convention,
        counting_convention=counting_convention,
        prefer_latest=True,
    )


def get_time_to_first_notice(
    source: LifecycleEventSource,
    *,
    as_of: date | datetime | UTCTimestamp,
    calendar: CalendarDefinition | BusinessDayCalendar | None = None,
    day_count_convention: DayCountConvention | str | None = None,
    counting_convention: str | None = None,
) -> TimeToMilestoneResult:
    return get_time_to_milestone(
        source,
        LifecycleEventType.FIRST_NOTICE,
        as_of=as_of,
        calendar=calendar,
        day_count_convention=day_count_convention,
        counting_convention=counting_convention,
    )


def get_time_to_delivery(
    source: LifecycleEventSource,
    *,
    as_of: date | datetime | UTCTimestamp,
    calendar: CalendarDefinition | BusinessDayCalendar | None = None,
    day_count_convention: DayCountConvention | str | None = None,
    counting_convention: str | None = None,
) -> TimeToMilestoneResult:
    return get_time_to_milestone(
        source,
        LifecycleEventType.FIRST_DELIVERY,
        fallback_milestones=(LifecycleEventType.DELIVERY_START,),
        as_of=as_of,
        calendar=calendar,
        day_count_convention=day_count_convention,
        counting_convention=counting_convention,
    )


def get_time_to_settlement(
    source: LifecycleEventSource,
    *,
    as_of: date | datetime | UTCTimestamp,
    calendar: CalendarDefinition | BusinessDayCalendar | None = None,
    day_count_convention: DayCountConvention | str | None = None,
    counting_convention: str | None = None,
) -> TimeToMilestoneResult:
    return get_time_to_milestone(
        source,
        LifecycleEventType.FINAL_SETTLEMENT,
        fallback_milestones=(LifecycleEventType.CASH_SETTLEMENT, LifecycleEventType.PAYMENT_DUE),
        as_of=as_of,
        calendar=calendar,
        day_count_convention=day_count_convention,
        counting_convention=counting_convention,
        prefer_latest=True,
    )
