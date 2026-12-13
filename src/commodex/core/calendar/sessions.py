"""Intraday schedules with assigned trade dates and independent permissions.

All windows are half-open and durations are exact timedeltas. This module describes
published/planned availability, never live instrument status. No venue rules are
embedded. Local template boundaries reject DST ambiguity unless explicitly resolved.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta

from .business_days import BusinessDayCalendar
from .enums import (
    AmbiguousTimePolicy,
    CalendarStatus,
    NonexistentTimePolicy,
    SessionState,
)
from .exceptions import (
    InvalidSessionError,
    SessionDataUnavailableError,
    SessionNotFoundError,
    SessionOverlapError,
)
from .timezones import get_timezone, localise
from .types import (
    CalendarProvenance,
    DateRange,
    IntervalSet,
    SessionInterval,
    SessionTemplate,
    TimeInterval,
    TradeDate,
    TradingSession,
    UTCTimestamp,
)

_PERMISSIONS = {
    "execution": "execution_allowed",
    "order_entry": "order_entry_allowed",
    "order_cancel": "order_cancel_allowed",
}
_INACTIVE = {
    SessionState.BREAK,
    SessionState.MAINTENANCE,
    SessionState.HALTED,
    SessionState.CLOSED,
}


def _date(value):
    if isinstance(value, TradeDate):
        return value.value
    if type(value) is not date:
        raise TypeError("Expected a date or TradeDate.")
    return value


def _utc(value):
    return value if isinstance(value, UTCTimestamp) else UTCTimestamp(value)


def _source():
    return CalendarProvenance(
        "Unspecified session schedule", status=CalendarStatus.PROJECTED
    )


def _provenance(value):
    if not isinstance(value, CalendarProvenance):
        raise TypeError("Expected CalendarProvenance.")
    return value


def _templates(values):
    result = tuple(values)
    for template in result:
        if not isinstance(template, SessionTemplate):
            raise TypeError("Expected SessionTemplate.")
        if not -366 <= template.open_day_offset <= template.close_day_offset <= 366:
            raise InvalidSessionError("Template day offsets must lie in -366..366.")
    return result


def _visible(source, as_of):
    return (
        as_of is None
        or source.published_at is not None
        and source.published_at <= as_of
    )


@dataclass(frozen=True, slots=True)
class SessionSchedule:
    """Effective-dated template version; effective_to is exclusive.

    Settlement templates are independent overlays and may overlap trading.
    Other templates form a non-overlapping state timeline. TAS/TAM are supplied
    as named segments with the appropriate permissions, without exchange defaults.
    """

    templates: tuple[SessionTemplate, ...]
    effective_from: date = date(1583, 1, 1)
    effective_to: date | None = None
    version: str = "1"
    provenance: CalendarProvenance = None

    def __post_init__(self):
        object.__setattr__(self, "templates", _templates(self.templates))
        object.__setattr__(self, "effective_from", _date(self.effective_from))
        if self.effective_to is not None:
            object.__setattr__(self, "effective_to", _date(self.effective_to))
        if (
            self.effective_to is not None
            and _date(self.effective_to) <= self.effective_from
        ):
            raise ValueError("Schedule effective range must be nonempty.")
        if not isinstance(self.version, str) or not self.version.strip():
            raise ValueError("Schedule version must be nonempty.")
        object.__setattr__(
            self,
            "provenance",
            _source() if self.provenance is None else _provenance(self.provenance),
        )


@dataclass(frozen=True, slots=True)
class SessionOverride:
    """Published exceptional session; open_at/close_at clip absolute instants.

    An empty templates tuple is a complete closure. Reopening bypasses normal
    date and template-weekday eligibility. Interruptions disable all permissions.
    """

    calendar_id: str
    trade_date: date
    templates: tuple[SessionTemplate, ...] | None = None
    closed: bool = False
    reopen: bool = False
    open_at: UTCTimestamp | datetime | None = None
    close_at: UTCTimestamp | datetime | None = None
    interruptions: tuple[TimeInterval, ...] = ()
    provenance: CalendarProvenance = None

    def __post_init__(self):
        object.__setattr__(self, "trade_date", _date(self.trade_date))
        if not isinstance(self.calendar_id, str) or not self.calendar_id.strip():
            raise ValueError("calendar_id must be nonempty.")
        if type(self.closed) is not bool or type(self.reopen) is not bool:
            raise TypeError("closed and reopen must be bool.")
        if self.templates is not None:
            object.__setattr__(self, "templates", _templates(self.templates))
        for field in ("open_at", "close_at"):
            if getattr(self, field) is not None:
                object.__setattr__(self, field, _utc(getattr(self, field)))
        if (
            self.open_at is not None
            and self.close_at is not None
            and self.open_at >= self.close_at
        ):
            raise InvalidSessionError("Exceptional open must precede close.")
        object.__setattr__(self, "interruptions", tuple(self.interruptions))
        if any(
            not isinstance(iv, TimeInterval) or iv.is_empty()
            for iv in self.interruptions
        ):
            raise InvalidSessionError("Interruptions must be nonempty TimeIntervals.")
        if self.closed and (
            self.reopen
            or self.templates
            or self.open_at
            or self.close_at
            or self.interruptions
        ):
            raise InvalidSessionError("Closure cannot contain reopening instructions.")
        object.__setattr__(
            self,
            "provenance",
            _source() if self.provenance is None else _provenance(self.provenance),
        )


@dataclass(frozen=True, slots=True)
class SessionCalendar:
    calendar_id: str
    timezone: str
    schedules: tuple[SessionSchedule, ...]
    business_calendar: object = None
    overrides: tuple[SessionOverride, ...] = ()
    valid_from: date = date(1583, 1, 1)
    valid_to: date = date.max
    ambiguous: AmbiguousTimePolicy = AmbiguousTimePolicy.RAISE
    nonexistent: NonexistentTimePolicy = NonexistentTimePolicy.RAISE

    def __post_init__(self):
        if not isinstance(self.calendar_id, str) or not self.calendar_id.strip():
            raise ValueError("calendar_id must be nonempty.")
        get_timezone(self.timezone)
        object.__setattr__(self, "schedules", tuple(self.schedules))
        if not all(isinstance(s, SessionSchedule) for s in self.schedules):
            raise TypeError("Expected SessionSchedule.")
        object.__setattr__(self, "overrides", tuple(self.overrides))
        if any(
            not isinstance(o, SessionOverride) or o.calendar_id != self.calendar_id
            for o in self.overrides
        ):
            raise InvalidSessionError(
                "Override belongs to a different calendar or has an invalid type."
            )
        object.__setattr__(self, "valid_from", _date(self.valid_from))
        object.__setattr__(self, "valid_to", _date(self.valid_to))
        if self.valid_to < self.valid_from:
            raise ValueError("Calendar validity is reversed.")
        object.__setattr__(
            self, "ambiguous", AmbiguousTimePolicy.from_wire(self.ambiguous)
        )
        object.__setattr__(
            self, "nonexistent", NonexistentTimePolicy.from_wire(self.nonexistent)
        )
        if self.business_calendar is None:
            object.__setattr__(self, "business_calendar", BusinessDayCalendar())
        if not callable(getattr(self.business_calendar, "is_business_day", None)):
            raise TypeError("business_calendar requires is_business_day(date).")

    def session_for_date(self, day, *, as_of=None):
        return get_session(self, day, as_of=as_of)

    def is_trading_day(self, day, *, as_of=None):
        session = get_session(self, day, as_of=as_of)
        return session is not None and bool(
            get_session_intervals(session, permission="execution")
        )

    def session_intervals(self, start, end, *, permission="execution", as_of=None):
        return session_intervals(self, start, end, permission=permission, as_of=as_of)


def _publication(source):
    return source.published_at or UTCTimestamp(datetime.min.replace(tzinfo=UTC))


def _select(records, key):
    if not records:
        return None
    ranked = sorted(records, key=key)
    if any(item != ranked[-1] for item in ranked if key(item) == key(ranked[-1])):
        raise InvalidSessionError("Conflicting simultaneous session publications.")
    return ranked[-1]


def _instantiate(calendar, template, day):
    def boundary(offset, clock):
        return localise(
            datetime.combine(day + timedelta(days=offset), clock),
            calendar.timezone,
            ambiguous=calendar.ambiguous,
            nonexistent=calendar.nonexistent,
        )

    return SessionInterval(
        boundary(template.open_day_offset, template.open_local),
        boundary(template.close_day_offset, template.close_local),
        state=template.state,
        segment=template.segment,
        is_settlement_window=template.is_settlement_window,
        execution_allowed=template.execution_allowed,
        order_entry_allowed=template.order_entry_allowed,
        order_cancel_allowed=template.order_cancel_allowed,
    )


def get_session(calendar: SessionCalendar, trade_date, *, as_of=None):
    """Return a scheduled session, None for closure, or raise for missing data."""
    day = _date(trade_date)
    if isinstance(trade_date, TradeDate) and trade_date.calendar_id not in (
        None,
        calendar.calendar_id,
    ):
        raise InvalidSessionError("TradeDate belongs to a different calendar.")
    if not calendar.valid_from <= day <= calendar.valid_to:
        raise SessionDataUnavailableError(
            "Requested trade date is outside calendar coverage."
        )
    cutoff = None if as_of is None else _utc(as_of)
    override = _select(
        [
            o
            for o in calendar.overrides
            if o.trade_date == day and _visible(o.provenance, cutoff)
        ],
        lambda o: _publication(o.provenance),
    )
    if override is not None and override.provenance.status == CalendarStatus.WITHDRAWN:
        override = None
    if override is not None and (override.closed or override.templates == ()):
        return None
    business = calendar.business_calendar
    if cutoff is not None:
        from .holidays import HolidayCalendar, HolidayCalendarView
        from .types import CalendarDefinition, CalendarSnapshot

        if isinstance(business, HolidayCalendar):
            business = business._at(cutoff)
        elif isinstance(business, CalendarDefinition):
            business = business.snapshot(cutoff)
        elif (
            isinstance(business, (HolidayCalendarView, CalendarSnapshot))
            and business.as_of != cutoff
        ):
            raise InvalidSessionError(
                "Session and business-calendar publication cutoffs disagree."
            )
    if not (override is not None and override.reopen) and not business.is_business_day(
        day
    ):
        return None
    schedule = _select(
        [
            s
            for s in calendar.schedules
            if s.effective_from <= day
            and (s.effective_to is None or day < s.effective_to)
            and _visible(s.provenance, cutoff)
        ],
        lambda s: (_publication(s.provenance), s.effective_from),
    )
    if schedule is not None and schedule.provenance.status == CalendarStatus.WITHDRAWN:
        schedule = None
    if schedule is None and (override is None or override.templates is None):
        raise SessionDataUnavailableError(
            "No published session templates cover the eligible trade date."
        )
    templates = (
        override.templates
        if override is not None and override.templates is not None
        else schedule.templates
    )
    source = override.provenance if override is not None else schedule.provenance
    segments, settlements = [], []
    for template in templates:
        if not (
            override is not None and override.reopen
        ) and not template.applicable_weekdays.is_working_weekday(day.weekday()):
            continue
        interval = _instantiate(calendar, template, day)
        if override is not None:
            start = (
                max(interval.start, override.open_at)
                if override.open_at is not None
                else interval.start
            )
            end = (
                min(interval.end, override.close_at)
                if override.close_at is not None
                else interval.end
            )
            if start >= end:
                continue
            interval = replace(interval, start=start, end=end)
        if interval.is_settlement_window:
            settlements.append(interval.to_time_interval())
        else:
            segments.append(interval)
    if not segments:
        return None
    segments.sort(key=lambda iv: iv.start)
    envelope = TimeInterval(segments[0].start, max(iv.end for iv in segments))
    windows = IntervalSet(settlements).intersection(IntervalSet((envelope,))).intervals
    interruptions = (
        ()
        if override is None
        else IntervalSet(override.interruptions)
        .intersection(IntervalSet((envelope,)))
        .intervals
    )
    # An exception can amend an indicative base schedule; retain both sources in
    # the resulting provenance rather than silently losing the governing method.
    if override is not None and schedule is not None:
        source = replace(
            source,
            notes=(
                *source.notes,
                f"Base schedule {schedule.version}: {schedule.provenance.source}",
            ),
        )
        if schedule.provenance.status not in {
            CalendarStatus.CONFIRMED,
            CalendarStatus.REVISED,
        }:
            source = replace(source, status=CalendarStatus.PROJECTED)
    return TradingSession(
        day,
        calendar_id=calendar.calendar_id,
        intervals=segments,
        settlement_windows=windows,
        interruptions=interruptions,
        provenance=source,
        is_half_day=override is not None and override.close_at is not None,
    )


def get_sessions(calendar, start, end=None, *, as_of=None):
    """Select assigned trade dates in [start,end); intervals may lie outside it."""
    if isinstance(start, DateRange):
        start, end = start.start, start.end
    start = _date(start)
    if end is None:
        session = get_session(calendar, start, as_of=as_of)
        return () if session is None else (session,)
    end = _date(end)
    if start > end:
        raise ValueError("Session date range is reversed.")
    result = []
    for offset in range((end - start).days):
        session = get_session(calendar, start + timedelta(days=offset), as_of=as_of)
        if session is not None:
            result.append(session)
    _validate_assignment(result)
    return tuple(result)


def _validate_assignment(result):
    ordered = sorted(result, key=lambda s: s.open_time)
    if any(a.close_time > b.open_time for a, b in itertools.pairwise(ordered)):
        raise SessionOverlapError(
            "Assigned session envelopes overlap; timestamp mapping would be ambiguous."
        )


def get_session_intervals(session, *, permission=None, states=None):
    """Return state/permission-selected segments after removing interruptions."""
    if permission is not None and permission not in _PERMISSIONS:
        raise ValueError("Unknown session permission.")
    selected = None if states is None else {SessionState.from_wire(s) for s in states}
    result = []
    for segment in session.intervals:
        if selected is not None and segment.state not in selected:
            continue
        if permission is not None and not getattr(segment, _PERMISSIONS[permission]):
            continue
        windows = IntervalSet((segment.to_time_interval(),)).difference(
            IntervalSet(session.interruptions)
        )
        result.extend(
            replace(segment, start=iv.start, end=iv.end) for iv in windows.intervals
        )
    return tuple(result)


def _offsets(calendar):
    templates = [t for s in calendar.schedules for t in s.templates]
    templates.extend(t for o in calendar.overrides for t in (o.templates or ()))
    return (
        min((t.open_day_offset for t in templates), default=0),
        max((t.close_day_offset for t in templates), default=0),
    )


def _label_bounds(calendar, start, end):
    low, high = _offsets(calendar)
    zone = get_timezone(calendar.timezone)
    first = start.value.astimezone(zone).date().toordinal() - high
    last = end.value.astimezone(zone).date().toordinal() - low
    return max(calendar.valid_from.toordinal(), first), min(
        calendar.valid_to.toordinal(), last
    )


def session_for_timestamp(calendar, timestamp, *, as_of=None):
    """Map a timestamp to its assigned session, including internal breaks/gaps."""
    instant = _utc(timestamp)
    first, last = _label_bounds(calendar, instant, instant)
    matches = []
    for ordinal in range(first, last + 1):
        session = get_session(calendar, date.fromordinal(ordinal), as_of=as_of)
        if session is not None and session.open_time <= instant < session.close_time:
            matches.append(session)
    if len(matches) > 1:
        raise SessionOverlapError("Timestamp maps to multiple trade dates.")
    return matches[0] if matches else None


def trade_date_for_timestamp(calendar, timestamp, *, as_of=None):
    session = session_for_timestamp(calendar, timestamp, as_of=as_of)
    return None if session is None else session.trade_date.value


def _active(calendar, timestamp, as_of):
    instant = _utc(timestamp)
    session = session_for_timestamp(calendar, instant, as_of=as_of)
    if session is None:
        return None
    return next(
        (s for s in get_session_intervals(session) if s.contains(instant)), None
    )


def is_session_open(calendar, timestamp, *, as_of=None):
    interval = _active(calendar, timestamp, as_of)
    return interval is not None and interval.state not in _INACTIVE


def is_trading_allowed(calendar, timestamp, *, as_of=None):
    interval = _active(calendar, timestamp, as_of)
    return interval is not None and interval.execution_allowed


def is_order_entry_allowed(calendar, timestamp, *, as_of=None):
    interval = _active(calendar, timestamp, as_of)
    return interval is not None and interval.order_entry_allowed


def is_order_cancellation_allowed(calendar, timestamp, *, as_of=None):
    interval = _active(calendar, timestamp, as_of)
    return interval is not None and interval.order_cancel_allowed


def _limit(value):
    if type(value) is not int or not 1 <= value <= 366:
        raise ValueError("max_search_days must be an integer in 1..366.")
    return value


def _search_session(calendar, day, direction, include_start, max_search_days, as_of):
    ordinal = _date(day).toordinal()
    for offset in range(0 if include_start else 1, _limit(max_search_days) + 1):
        candidate = ordinal + offset * direction
        if (
            calendar.valid_from.toordinal()
            <= candidate
            <= calendar.valid_to.toordinal()
        ):
            session = get_session(calendar, date.fromordinal(candidate), as_of=as_of)
            if session is not None:
                return session
    raise SessionNotFoundError("No session within the bounded search.")


def next_session(
    calendar, day, *, include_start=False, max_search_days=366, as_of=None
):
    return _search_session(calendar, day, 1, include_start, max_search_days, as_of)


def previous_session(
    calendar, day, *, include_start=False, max_search_days=366, as_of=None
):
    return _search_session(calendar, day, -1, include_start, max_search_days, as_of)


def _windows(session, permission):
    return IntervalSet(
        s.to_time_interval()
        for s in get_session_intervals(session, permission=permission)
    )


def session_open(session, *, permission=None):
    windows = _windows(session, permission).intervals
    return windows[0].start if windows else None


def session_close(session, *, permission=None):
    windows = _windows(session, permission).intervals
    return windows[-1].end if windows else None


def _boundary(
    calendar, timestamp, close, include_start, max_search_days, permission, as_of
):
    instant = _utc(timestamp)
    first, _ = _label_bounds(calendar, instant, instant)
    low, high = _offsets(calendar)
    last = min(
        calendar.valid_to.toordinal(), first + _limit(max_search_days) + high - low
    )
    best = None
    zone = get_timezone(calendar.timezone)
    for ordinal in range(first, last + 1):
        if (
            best is not None
            and ordinal + low > best.value.astimezone(zone).date().toordinal()
        ):
            break
        session = get_session(calendar, date.fromordinal(ordinal), as_of=as_of)
        if session is None:
            continue
        for window in _windows(session, permission).intervals:
            boundary = window.end if close else window.start
            if (boundary >= instant if include_start else boundary > instant) and (
                best is None or boundary < best
            ):
                best = boundary
    if best is None:
        raise SessionNotFoundError("No permission boundary within the bounded search.")
    return best


def next_open(
    calendar,
    timestamp,
    *,
    permission="execution",
    include_start=False,
    max_search_days=366,
    as_of=None,
):
    return _boundary(
        calendar, timestamp, False, include_start, max_search_days, permission, as_of
    )


def next_close(
    calendar,
    timestamp,
    *,
    permission="execution",
    include_start=False,
    max_search_days=366,
    as_of=None,
):
    return _boundary(
        calendar, timestamp, True, include_start, max_search_days, permission, as_of
    )


def _duration(windows):
    return sum((iv.duration for iv in windows.intervals), timedelta())


def session_duration(session, *, permission="execution"):
    return _duration(_windows(session, permission))


def remaining_trading_duration(session, timestamp):
    instant = _utc(timestamp)
    if instant >= session.close_time:
        return timedelta()
    return _duration(
        _windows(session, "execution").intersection(
            IntervalSet(
                (TimeInterval(max(instant, session.open_time), session.close_time),)
            )
        )
    )


def trading_duration(calendar, start, end=None, *, as_of=None):
    """Actual execution time; dates select trade labels, instants clip UTC time."""
    if isinstance(start, DateRange) or type(start) is date:
        return sum(
            (
                session_duration(s)
                for s in get_sessions(calendar, start, end, as_of=as_of)
            ),
            timedelta(),
        )
    return _duration(session_intervals(calendar, start, end, as_of=as_of))


def session_intervals(calendar, start, end, *, permission="execution", as_of=None, states=None):
    """Permission windows within an absolute domain, optionally restricted by state."""
    if permission is not None and permission not in _PERMISSIONS:
        raise ValueError("Unknown session permission.")
    window = TimeInterval(_utc(start), _utc(end))
    if window.is_empty():
        return IntervalSet(())
    first, last = _label_bounds(calendar, window.start, window.end)
    selected = None if states is None else tuple(states)
    windows, records = [], []
    for ordinal in range(first, last + 1):
        session = get_session(calendar, date.fromordinal(ordinal), as_of=as_of)
        if session is not None:
            records.append(session)
            windows.extend(
                segment.to_time_interval()
                for segment in get_session_intervals(session, permission=permission, states=selected)
            )
    _validate_assignment(records)
    return IntervalSet(windows).intersection(IntervalSet((window,)))


def get_breaks(session):
    return tuple(
        s.to_time_interval()
        for s in session.intervals
        if s.state in {SessionState.BREAK, SessionState.MAINTENANCE}
    )


def get_interruptions(session):
    return IntervalSet(
        (
            *session.interruptions,
            *(
                s.to_time_interval()
                for s in session.intervals
                if s.state == SessionState.HALTED
            ),
        )
    ).intervals


def get_settlement_windows(session):
    return session.settlement_windows


def get_auction_windows(session):
    return tuple(
        s.to_time_interval()
        for s in get_session_intervals(session, states=(SessionState.AUCTION,))
    )


def session_overlap(first, second, *, permission="execution"):
    return _windows(first, permission).intersection(_windows(second, permission))


def session_gaps(session, *, permission="execution"):
    return IntervalSet(
        (TimeInterval(session.open_time, session.close_time),)
    ).difference(_windows(session, permission))


__all__ = [
    "SessionCalendar",
    "SessionInterval",
    "SessionOverride",
    "SessionSchedule",
    "SessionTemplate",
    "TradingSession",
    "get_auction_windows",
    "get_breaks",
    "get_interruptions",
    "get_session",
    "get_session_intervals",
    "get_sessions",
    "get_settlement_windows",
    "is_order_cancellation_allowed",
    "is_order_entry_allowed",
    "is_session_open",
    "is_trading_allowed",
    "next_close",
    "next_open",
    "next_session",
    "previous_session",
    "remaining_trading_duration",
    "session_close",
    "session_duration",
    "session_for_timestamp",
    "session_gaps",
    "session_intervals",
    "session_open",
    "session_overlap",
    "trade_date_for_timestamp",
    "trading_duration",
]
