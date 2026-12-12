"""Arithmetic on designated trade dates with session-based qualification.

Business-day arithmetic supplies bounded date traversal only. Eligibility is
always decided from qualifying session intervals after interruptions; an open
business date alone never establishes a trading date. No exchange rules or
real-time market status are inferred. Ranges are half-open; ordinals are 1-based.

Strict policy rejects missing and projected session data. Explicit research
policies always return TradingDayResult, preserving projection/fallback metadata.
For these results read .value explicitly. return_result=True enables the same
metadata envelope in strict calculations. Session snapshots are reused within
each calculation using a bounded local LRU, never across historical contexts.
"""

from __future__ import annotations

from bisect import bisect_left
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date, timedelta

from . import business_days as bd
from . import sessions as se
from .enums import CalendarStatus, SessionState
from .exceptions import (
    InvalidOffsetError,
    InvalidSessionError,
    SessionDataUnavailableError,
    UnconfirmedCalendarError,
)
from .types import DateRange, SessionInterval, TradingSession, UTCTimestamp


@dataclass(frozen=True, slots=True)
class TradingDayPolicy:
    include_pre_open: bool = False
    auctions: str = "execution"
    minimum_duration: timedelta = timedelta(microseconds=1)
    allow_projected: bool = False
    missing_data: str = "raise"

    def __post_init__(self):
        if (
            type(self.include_pre_open) is not bool
            or type(self.allow_projected) is not bool
        ):
            raise TypeError("Trading-day permission flags must be bools.")
        if self.auctions not in (
            "execution",
            "include",
            "exclude",
        ) or self.missing_data not in ("raise", "closed"):
            raise ValueError(
                "auctions must be execution/include/exclude; missing_data must be raise/closed."
            )
        if (
            not isinstance(self.minimum_duration, timedelta)
            or self.minimum_duration <= timedelta()
        ):
            raise ValueError("minimum_duration must be a positive exact timedelta.")


@dataclass(frozen=True, slots=True)
class TradingDayQualification:
    trade_date: date
    eligible: bool
    status: CalendarStatus | None
    is_projected: bool
    qualifying_intervals: tuple[SessionInterval, ...]
    session: TradingSession | None
    reason: str

    def __bool__(self):
        return self.eligible


@dataclass(frozen=True, slots=True)
class TradingDayResult:
    value: object
    calendar_id: str | None
    calendar_version: str | None
    as_of: UTCTimestamp | None
    is_projected: bool
    warnings: tuple[str, ...]
    qualifications: tuple[TradingDayQualification, ...]
    trace_truncated: bool

    def __bool__(self):
        raise TypeError(
            "Use TradingDayResult.value explicitly; retain projected/fallback metadata."
        )


@dataclass(frozen=True, slots=True)
class TradingDayIndex:
    date_range: DateRange
    dates: tuple[date, ...]
    calendar_id: str | None
    calendar_version: str | None
    is_projected: bool = False

    def __post_init__(self):
        if not isinstance(self.date_range, DateRange):
            raise TypeError("TradingDayIndex requires a DateRange.")
        object.__setattr__(self, "dates", tuple(self.dates))
        if any(
            type(day) is not date
            or not self.date_range.start <= day < self.date_range.end
            for day in self.dates
        ) or self.dates != tuple(sorted(set(self.dates))):
            raise ValueError(
                "Trading-day index dates must be unique, sorted, and covered by its half-open domain."
            )

    def contains(self, day):
        self._coverage(day)
        index = bisect_left(self.dates, day)
        return index < len(self.dates) and self.dates[index] == day

    def ordinal(self, day):
        if not self.contains(day):
            raise InvalidOffsetError("A non-trading date has no trading-day ordinal.")
        return bisect_left(self.dates, day) + 1

    def count(self, start, end):
        bd._date(start)
        bd._date(end)
        if not self.date_range.start <= start <= end <= self.date_range.end:
            raise ValueError("Requested count is outside trading index coverage.")
        return bisect_left(self.dates, end) - bisect_left(self.dates, start)

    def _coverage(self, day):
        if not self.date_range.start <= bd._date(day) < self.date_range.end:
            raise ValueError("Requested date is outside trading index coverage.")


class _Eligibility:
    def __init__(self, calendar, policy, as_of):
        if calendar is None:
            raise TypeError(
                "Supply a product session calendar; no business-calendar fallback is permitted."
            )
        self.calendar = calendar
        self.policy = TradingDayPolicy() if policy is None else policy
        if not isinstance(self.policy, TradingDayPolicy):
            raise TypeError("Expected TradingDayPolicy.")
        pinned = getattr(calendar, "as_of", None)
        pinned = (
            pinned
            if pinned is None or isinstance(pinned, UTCTimestamp)
            else UTCTimestamp(pinned)
        )
        self.as_of = (
            as_of
            if as_of is None or isinstance(as_of, UTCTimestamp)
            else UTCTimestamp(as_of)
        )
        if pinned is not None and self.as_of is not None and pinned != self.as_of:
            raise ValueError(
                "Trading calculation cutoff conflicts with the supplied calendar snapshot."
            )
        self.as_of = pinned if self.as_of is None else self.as_of
        source = getattr(calendar, "definition", calendar)
        self.native = source if isinstance(source, se.SessionCalendar) else None
        self.provider = (
            source if callable(getattr(source, "session_for_date", None)) else calendar
        )
        if self.native is None and not callable(
            getattr(self.provider, "session_for_date", None)
        ):
            raise TypeError(
                "Calendar must supply sessions; business-day predicates are insufficient."
            )
        self.calendar_id = getattr(
            calendar, "calendar_id", getattr(source, "calendar_id", None)
        )
        self.version = getattr(calendar, "version", getattr(source, "version", None))
        self.valid_from = getattr(source, "valid_from", date.min)
        self.valid_to = getattr(source, "valid_to", None) or date.max
        self._cache, self._warnings = OrderedDict(), set()
        self.is_projected, self.trace_truncated = False, False

    def _get_session(self, day):
        if self.native is not None:
            return se.get_session(self.native, day, as_of=self.as_of)
        if self.as_of is None:
            session = self.provider.session_for_date(day)
        else:
            session = self.provider.session_for_date(day, as_of=self.as_of)
        if hasattr(self.provider, "is_projected"):
            self.is_projected = self.is_projected or bool(self.provider.is_projected)
        if hasattr(self.provider, "warnings"):
            self._warnings.update(self.provider.warnings)
        return session

    def qualify(self, day):
        day = bd._date(day)
        if day in self._cache:
            qualification = self._cache.pop(day)
            self._cache[day] = qualification
            return qualification
        try:
            session = self._get_session(day)
        except SessionDataUnavailableError:
            if self.policy.missing_data == "raise":
                raise
            self._warnings.add("Missing session data explicitly treated as closed.")
            result = TradingDayQualification(
                day, False, None, False, (), None, "missing_data_assumed_closed"
            )
            return self._store(day, result)
        if session is not None and (
            not isinstance(session, TradingSession)
            or session.trade_date.value != day
            or self.calendar_id is not None
            and session.calendar_id != self.calendar_id
        ):
            raise InvalidSessionError(
                "Session identity or designated trade date disagrees with the requested product calendar."
            )
        status = None if session is None else session.status
        if session is not None and session.provenance.status in (
            CalendarStatus.PROJECTED,
            CalendarStatus.PROVISIONAL,
            CalendarStatus.WITHDRAWN,
        ):
            status = session.provenance.status
        # A projected complete closure has no TradingSession object. Retain the
        # effective notice's status rather than classifying it as confirmed.
        if session is None and self.native is not None:
            notice = se._select(
                [
                    item
                    for item in self.native.overrides
                    if item.trade_date == day
                    and se._visible(item.provenance, self.as_of)
                ],
                lambda item: se._publication(item.provenance),
            )
            if (
                notice is not None
                and notice.provenance.status != CalendarStatus.WITHDRAWN
            ):
                status = notice.provenance.status
            else:
                schedule = se._select(
                    [
                        item
                        for item in self.native.schedules
                        if item.effective_from <= day
                        and (item.effective_to is None or day < item.effective_to)
                        and se._visible(item.provenance, self.as_of)
                    ],
                    lambda item: (
                        se._publication(item.provenance),
                        item.effective_from,
                    ),
                )
                if (
                    schedule is not None
                    and schedule.provenance.status != CalendarStatus.WITHDRAWN
                ):
                    status = schedule.provenance.status
        if self.native is not None:
            from .holidays import HolidayCalendar, get_holidays_for_date

            business = self.native.business_calendar
            holiday_calendar = getattr(business, "definition", business)
            if isinstance(holiday_calendar, HolidayCalendar):
                notice = se._select(
                    [
                        item
                        for item in self.native.overrides
                        if item.trade_date == day
                        and se._visible(item.provenance, self.as_of)
                    ],
                    lambda item: se._publication(item.provenance),
                )
                independent = (
                    notice is not None
                    and notice.provenance.status != CalendarStatus.WITHDRAWN
                    and (notice.reopen or notice.closed or notice.templates == ())
                )
                if not independent:
                    labels = get_holidays_for_date(business, day, as_of=self.as_of)
                    working = tuple(item for item in labels if item.is_working_day)
                    projected_basis = (
                        working
                        if working
                        else tuple(item for item in labels if not item.is_half_day)
                        if holiday_calendar.weekmask.is_working_weekday(day.weekday())
                        else ()
                    )
                    if any(
                        item.status
                        in (CalendarStatus.PROJECTED, CalendarStatus.PROVISIONAL)
                        for item in projected_basis
                    ):
                        status = CalendarStatus.PROJECTED
        projected = status in (CalendarStatus.PROJECTED, CalendarStatus.PROVISIONAL)
        if projected and not self.policy.allow_projected:
            raise UnconfirmedCalendarError(
                "Projected session data requires explicit TradingDayPolicy authorisation.",
                calendar_id=self.calendar_id,
                requested_date=day,
            )
        self.is_projected = self.is_projected or projected
        selected = []
        if session is not None and status != CalendarStatus.WITHDRAWN:
            for interval in se.get_session_intervals(session):
                state = interval.state
                qualifies = (
                    state == SessionState.TRADING
                    and interval.execution_allowed
                    or state == SessionState.AUCTION
                    and (
                        self.policy.auctions == "include"
                        or self.policy.auctions == "execution"
                        and interval.execution_allowed
                    )
                    or state == SessionState.PRE_OPEN
                    and self.policy.include_pre_open
                )
                if qualifies:
                    selected.append(interval)
        duration = sum(
            (interval.end.value - interval.start.value for interval in selected),
            timedelta(),
        )
        eligible = bool(selected) and duration >= self.policy.minimum_duration
        reason = (
            "qualifying_trading"
            if eligible
            else "closed"
            if session is None
            else "no_qualifying_trading"
        )
        return self._store(
            day,
            TradingDayQualification(
                day, eligible, status, projected, tuple(selected), session, reason
            ),
        )

    def _store(self, day, result):
        self._cache[day] = result
        if len(self._cache) > 4096:
            self._cache.popitem(last=False)
            self.trace_truncated = True
        return result

    def is_business_day(self, day):
        # The date traversal engine calls this adapter, never the underlying
        # calendar's business-day predicate as a trading-day classification.
        return self.qualify(day).eligible

    def finish(self, value, return_result):
        if type(return_result) is not bool:
            raise TypeError("return_result must be a bool.")
        if (
            return_result
            or self.policy.allow_projected
            or self.policy.missing_data != "raise"
            or self.is_projected
            or self._warnings
        ):
            return TradingDayResult(
                value,
                self.calendar_id,
                self.version,
                self.as_of,
                self.is_projected,
                tuple(sorted(self._warnings)),
                tuple(self._cache.values()),
                self.trace_truncated,
            )
        return value


_HIST_KEYS = (
    "registry",
    "calendar_id",
    "version",
    "desk",
    "unknown_publication",
    "allow_projected",
    "recorded_as_of",
)


def _day_arg(day, kwargs):
    if "date" in kwargs:
        if day is not None:
            raise TypeError("Supply day or date, not both.")
        return kwargs.pop("date")
    if day is None:
        raise TypeError("Trading-day calculation requires day (or date=...).")
    return day


def _make_engine(calendar, policy, as_of, options):
    from dataclasses import replace

    from .historical import HistoricalCalendar, bind_calendar
    from .versioning import CalendarVersionHistory

    hist = {k: options.pop(k) for k in _HIST_KEYS if k in options}
    allow_proj = hist.get("allow_projected", False)
    if type(allow_proj) is not bool:
        raise TypeError("allow_projected must be a bool.")
    if allow_proj:
        policy = (
            TradingDayPolicy(allow_projected=True)
            if policy is None
            else (
                policy
                if policy.allow_projected
                else replace(policy, allow_projected=True)
            )
        )
    if hist or isinstance(calendar, (str, CalendarVersionHistory, HistoricalCalendar)):
        hist.setdefault(
            "allow_projected", bool(policy is not None and policy.allow_projected)
        )
        calendar = bind_calendar(calendar, as_of=as_of, **hist)
        as_of = calendar.as_of
    return _Eligibility(calendar, policy, as_of)


def qualify_trading_day(day=None, calendar=None, *, policy=None, as_of=None, **options):
    """Return the session qualification and publication status for one trade label."""
    day = _day_arg(day, options)
    engine = _make_engine(calendar, policy, as_of, options)
    if options:
        raise TypeError(f"Unsupported qualify_trading_day options: {sorted(options)}")
    return engine.qualify(day)


def _run(
    function, calendar, *args, policy=None, as_of=None, return_result=False, **options
):
    engine = _make_engine(calendar, policy, as_of, options)
    if function in (bd.add_business_days, bd.subtract_business_days) and args[1] == 0:
        engine.qualify(args[0])
    return engine.finish(function(*args, calendar=engine, **options), return_result)


def is_trading_day(
    day=None, calendar=None, *, policy=None, as_of=None, return_result=False, **options
):
    day = _day_arg(day, options)
    engine = _make_engine(calendar, policy, as_of, options)
    if options:
        raise TypeError(f"Unsupported is_trading_day options: {sorted(options)}")
    return engine.finish(engine.qualify(day).eligible, return_result)


def is_non_trading_day(
    day=None, calendar=None, *, policy=None, as_of=None, return_result=False, **options
):
    day = _day_arg(day, options)
    engine = _make_engine(calendar, policy, as_of, options)
    if options:
        raise TypeError(f"Unsupported is_non_trading_day options: {sorted(options)}")
    return engine.finish(not engine.qualify(day).eligible, return_result)


def next_trading_day(day=None, calendar=None, **options):
    return _run(bd.next_business_day, calendar, _day_arg(day, options), **options)


def previous_trading_day(day=None, calendar=None, **options):
    return _run(bd.previous_business_day, calendar, _day_arg(day, options), **options)


def next_or_same_trading_day(day=None, calendar=None, **options):
    return _run(
        bd.next_or_same_business_day, calendar, _day_arg(day, options), **options
    )


def previous_or_same_trading_day(day=None, calendar=None, **options):
    return _run(
        bd.previous_or_same_business_day, calendar, _day_arg(day, options), **options
    )


def add_trading_days(day=None, days=None, calendar=None, **options):
    day = _day_arg(day, options)
    if days is None:
        raise TypeError("add_trading_days requires days.")
    return _run(bd.add_business_days, calendar, day, days, **options)


def subtract_trading_days(day=None, days=None, calendar=None, **options):
    day = _day_arg(day, options)
    if days is None:
        raise TypeError("subtract_trading_days requires days.")
    return _run(bd.subtract_business_days, calendar, day, days, **options)


def trading_day_distance(start, end, calendar=None, **options):
    return _run(bd.business_day_distance, calendar, start, end, **options)


def count_trading_days(start, end=None, *, calendar=None, **options):
    return _run(bd.business_days_between, calendar, start, end, **options)


def trading_date_range(start, end=None, *, calendar=None, **options):
    return _run(bd.business_date_range, calendar, start, end, **options)


def first_trading_day(period, calendar=None, **options):
    return _run(bd.first_business_day, calendar, period, **options)


def last_trading_day(period, calendar=None, **options):
    return _run(bd.last_business_day, calendar, period, **options)


def nth_trading_day(period, n, calendar=None, **options):
    return _run(bd.nth_business_day, calendar, period, n, **options)


def trading_day_of_month(day=None, calendar=None, **options):
    return _run(bd.business_day_of_month, calendar, _day_arg(day, options), **options)


def trading_day_of_quarter(day=None, calendar=None, **options):
    return _run(bd.business_day_of_quarter, calendar, _day_arg(day, options), **options)


def trading_day_of_year(day=None, calendar=None, **options):
    return _run(bd.business_day_of_year, calendar, _day_arg(day, options), **options)


def first_trading_day_of_month(year, month=None, *, calendar=None, **options):
    return _run(bd.first_business_day_of_month, calendar, year, month, **options)


def last_trading_day_of_month(year, month=None, *, calendar=None, **options):
    return _run(bd.last_business_day_of_month, calendar, year, month, **options)


def first_trading_day_of_quarter(year, quarter=None, *, calendar=None, **options):
    return _run(bd.first_business_day_of_quarter, calendar, year, quarter, **options)


def last_trading_day_of_quarter(year, quarter=None, *, calendar=None, **options):
    return _run(bd.last_business_day_of_quarter, calendar, year, quarter, **options)


def first_trading_day_of_year(year, calendar=None, **options):
    return _run(bd.first_business_day_of_year, calendar, year, **options)


def last_trading_day_of_year(year, calendar=None, **options):
    return _run(bd.last_business_day_of_year, calendar, year, **options)


def remaining_trading_days(
    day=None,
    calendar=None,
    *,
    period=None,
    include_day=False,
    policy=None,
    as_of=None,
    return_result=False,
    **options,
):
    """Eligible trade labels after day through period end; month is the default."""
    day = _day_arg(day, options)
    engine = _make_engine(calendar, policy, as_of, options)
    if options:
        raise TypeError(
            f"Unsupported remaining_trading_days options: {sorted(options)}"
        )
    bounds = bd._period_bounds(
        bd._period_for(day, "month") if period is None else period
    )
    if not bounds[0] <= bd._date(day) <= bounds[1]:
        raise ValueError("Requested date is outside the remaining-days period.")
    value = bd.business_days_between(
        day, bounds[1], engine, include_start=include_day, include_end=True
    )
    return engine.finish(value, return_result)


def trade_date_for_timestamp(
    timestamp, calendar=None, *, policy=None, as_of=None, return_result=False, **options
):
    """Use the session engine's designated date, including overnight envelopes.

    Generic providers must implement session_for_timestamp; civil-date guesses
    are deliberately forbidden. Internal scheduled breaks retain trade labels.
    """
    timestamp = (
        timestamp if isinstance(timestamp, UTCTimestamp) else UTCTimestamp(timestamp)
    )
    engine = _make_engine(calendar, policy, as_of, options)
    if options:
        raise TypeError(
            f"Unsupported trade_date_for_timestamp options: {sorted(options)}"
        )
    native = engine.native
    provider = engine.provider
    if native is None and isinstance(
        getattr(provider, "session_calendar", None), se.SessionCalendar
    ):
        provider = (
            provider._at(engine.as_of)
            if callable(getattr(provider, "_at", None))
            else provider
        )
        native = provider.session_calendar
    try:
        if native is not None:
            session = se.session_for_timestamp(native, timestamp, as_of=engine.as_of)
        else:
            mapper = getattr(provider, "session_for_timestamp", None)
            if not callable(mapper):
                raise TypeError(
                    "Timestamp mapping requires an explicit session_for_timestamp provider."
                )
            session = (
                mapper(timestamp)
                if engine.as_of is None
                else mapper(timestamp, as_of=engine.as_of)
            )
            if hasattr(provider, "is_projected"):
                engine.is_projected = engine.is_projected or bool(provider.is_projected)
            if hasattr(provider, "warnings"):
                engine._warnings.update(provider.warnings)
    except SessionDataUnavailableError:
        if engine.policy.missing_data == "raise":
            raise
        engine._warnings.add(
            "Missing session mapping data explicitly treated as unmapped."
        )
        return engine.finish(None, return_result)
    if session is not None and not isinstance(session, TradingSession):
        raise InvalidSessionError(
            "Timestamp provider must return a TradingSession or None."
        )
    if session is not None and (
        not session.open_time <= timestamp < session.close_time
        or engine.calendar_id is not None
        and session.calendar_id != engine.calendar_id
    ):
        raise InvalidSessionError(
            "Timestamp mapping disagrees with the session envelope or product identity."
        )
    value = None if session is None else session.trade_date.value
    if value is not None and not engine.qualify(value).eligible:
        value = None
    return engine.finish(value, return_result)


def trading_day_index(
    start,
    end,
    calendar=None,
    *,
    policy=None,
    as_of=None,
    return_result=False,
    **options,
):
    engine = _make_engine(calendar, policy, as_of, options)
    if options:
        raise TypeError(f"Unsupported trading_day_index options: {sorted(options)}")
    span = DateRange(start, end)
    dates = bd.business_date_range(span, calendar=engine)
    value = TradingDayIndex(
        span, dates, engine.calendar_id, engine.version, engine.is_projected
    )
    return engine.finish(value, return_result)


__all__ = [
    "TradingDayIndex",
    "TradingDayPolicy",
    "TradingDayQualification",
    "TradingDayResult",
    "add_trading_days",
    "count_trading_days",
    "first_trading_day",
    "first_trading_day_of_month",
    "first_trading_day_of_quarter",
    "first_trading_day_of_year",
    "is_non_trading_day",
    "is_trading_day",
    "last_trading_day",
    "last_trading_day_of_month",
    "last_trading_day_of_quarter",
    "last_trading_day_of_year",
    "next_or_same_trading_day",
    "next_trading_day",
    "nth_trading_day",
    "previous_or_same_trading_day",
    "previous_trading_day",
    "qualify_trading_day",
    "remaining_trading_days",
    "subtract_trading_days",
    "trade_date_for_timestamp",
    "trading_date_range",
    "trading_day_distance",
    "trading_day_index",
    "trading_day_of_month",
    "trading_day_of_quarter",
    "trading_day_of_year",
]
