"""Exchange trading exposure by assigned trade date, independent of business days."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from itertools import pairwise
from typing import Literal

from ...calendar.enums import SessionState
from ...calendar.sessions import SessionCalendar, get_sessions
from ...calendar.timezones import get_timezone
from ...calendar.types import IntervalSet, TimeInterval, TradingSession, UTCTimestamp

__all__ = [
    "TradingExposure",
    "trading_exposure",
    "scheduled_trading_exposure",
    "observed_trading_exposure",
    "trading_year_fraction",
]

_MINUTE = 60_000_000
_HOUR = 60 * _MINUTE


@dataclass(frozen=True, slots=True)
class TradingExposure:
    """One count per eligible template segment with positive remaining time.

    Overnight exposure is a subset of total exposure. It can overlap both
    auction and continuous trading. Durations are elapsed time, even across DST.
    """

    source: Literal["scheduled", "observed"]
    trade_dates: tuple[date, ...]
    trading_sessions: int
    trading_duration: timedelta
    auction_sessions: int
    auction_duration: timedelta
    continuous_sessions: int
    continuous_duration: timedelta
    overnight_sessions: int
    overnight_duration: timedelta

    @property
    def trading_dates(self) -> int:
        return len(self.trade_dates)

    @property
    def trading_minutes(self) -> Decimal:
        return Decimal(self.trading_duration // timedelta.resolution) / _MINUTE

    @property
    def trading_hours(self) -> Decimal:
        return Decimal(self.trading_duration // timedelta.resolution) / _HOUR


def _windows(values: Iterable[TimeInterval]) -> IntervalSet:
    windows = tuple(values)
    if any(not isinstance(iv, TimeInterval) or iv.is_empty() for iv in windows):
        raise ValueError("Expected nonempty TimeInterval observations or interruptions")
    return IntervalSet(windows)


def _overlapping(windows: IntervalSet, window: TimeInterval) -> IntervalSet:
    """Restrict a normalised external feed to the segments touching this window."""
    items = windows.intervals
    lo = bisect_right(items, window.start, key=lambda iv: iv.end)
    hi = bisect_left(items, window.end, key=lambda iv: iv.start)
    return IntervalSet(items[lo:hi])


def _measure(
    sessions: Iterable[TradingSession],
    timezone: str,
    source: Literal["scheduled", "observed"],
    observed: IntervalSet | None,
    interruptions: IntervalSet,
) -> TradingExposure:
    zone = get_timezone(timezone)
    dates = set()
    count = auctions = continuous = overnight = 0
    total = auction_time = continuous_time = overnight_time = timedelta()
    for session in sessions:
        published = IntervalSet(session.interruptions)
        for segment in session.intervals:
            if not segment.execution_allowed or segment.is_settlement_window:
                continue
            if segment.state not in (SessionState.TRADING, SessionState.AUCTION):
                continue
            window = segment.to_time_interval()
            eligible = IntervalSet((window,))
            if observed is not None:
                eligible = _overlapping(observed, window).intersection(window)
            excluded = published.union(_overlapping(interruptions, window))
            duration = eligible.difference(excluded).total_duration()
            if not duration:
                continue
            dates.add(session.trade_date.value)
            count += 1
            total += duration
            if segment.state == SessionState.AUCTION:
                auctions += 1
                auction_time += duration
            elif segment.segment == "continuous":
                continuous += 1
                continuous_time += duration
            # Classify the original session, not fragments left after halts.
            opening = window.start.value.astimezone(zone)
            closing = (window.end.value - timedelta.resolution).astimezone(zone)
            if opening.date() != closing.date():
                overnight += 1
                overnight_time += duration
    return TradingExposure(
        source=source, trade_dates=tuple(sorted(dates)),
        trading_sessions=count, trading_duration=total,
        auction_sessions=auctions, auction_duration=auction_time,
        continuous_sessions=continuous, continuous_duration=continuous_time,
        overnight_sessions=overnight, overnight_duration=overnight_time,
    )


def scheduled_trading_exposure(
    start: date,
    end: date,
    *,
    calendar: SessionCalendar,
    as_of: datetime | UTCTimestamp | None = None,
) -> TradingExposure:
    """Measure published trading templates on assigned dates in [start, end).

    Calendar supplies schedule versions, closures, early closes and interruptions.
    No overnight segment is clipped to the civil-date range.
    """
    sessions = get_sessions(calendar, start, end, as_of=as_of)
    return _measure(sessions, calendar.timezone, "scheduled", None, IntervalSet())


def observed_trading_exposure(
    start: date,
    end: date,
    *,
    calendar: SessionCalendar,
    observed_sessions: Iterable[TradingSession] | None = None,
    observed_intervals: Iterable[TimeInterval] | None = None,
    interruptions: Iterable[TimeInterval] | None = None,
    as_of: datetime | UTCTimestamp | None = None,
) -> TradingExposure:
    """Measure externally reported activity on assigned trade dates.

    Supply actual active windows or a complete interruption log, or both.
    With only a log, all other eligible time is assumed active. An empty
    activity feed means zero exposure. Overlapping observations count once.

    By default observations are clipped to the schedule. To replace that
    schedule (e.g. a late close), supply complete observed_sessions with
    exchange date labels and permissions. These must already reflect the
    desired publication cutoff.
    """
    if observed_sessions is None and observed_intervals is None and interruptions is None:
        raise ValueError("Observed exposure requires active intervals or an interruption log")
    active = None if observed_intervals is None else _windows(observed_intervals)
    excluded = IntervalSet() if interruptions is None else _windows(interruptions)
    if observed_sessions is None:
        sessions = get_sessions(calendar, start, end, as_of=as_of)
    else:
        if as_of is not None:
            raise ValueError("as_of only applies to calendar schedules")
        if type(start) is not date or type(end) is not date:
            raise TypeError("Expected civil dates")
        if start > end:
            raise ValueError("Reversed trading date range")
        records = []
        for record in observed_sessions:
            if not isinstance(record, TradingSession):
                raise TypeError("Expected TradingSession records")
            if record.calendar_id != calendar.calendar_id:
                raise ValueError("Observed session belongs to another calendar")
            if start <= record.trade_date.value < end:
                records.append(record)
        records.sort(key=lambda record: record.open_time)
        if any(a.close_time > b.open_time for a, b in pairwise(records)):
            raise ValueError("Overlapping observed sessions")
        sessions = tuple(records)
    return _measure(sessions, calendar.timezone, "observed", active, excluded)


trading_exposure = scheduled_trading_exposure


def trading_year_fraction(
    exposure: TradingExposure,
    reference_exposure: TradingExposure | int | float | Decimal | Fraction,
    *,
    measure: str = "trading_hours",
) -> Decimal:
    """Divide like measures. A numeric reference is expressed in the selected unit."""
    def amount(item: TradingExposure) -> Fraction:
        if not isinstance(item, TradingExposure):
            raise TypeError("Expected TradingExposure")
        if measure in ("trading_hours", "trading_minutes"):
            scale = _HOUR if measure == "trading_hours" else _MINUTE
            return Fraction(item.trading_duration // timedelta.resolution, scale)
        if measure in ("trading_dates", "trading_sessions", "auction_sessions",
                       "continuous_sessions", "overnight_sessions"):
            return Fraction(getattr(item, measure))
        if measure in ("trading_duration", "auction_duration", "continuous_duration",
                       "overnight_duration"):
            if not isinstance(reference_exposure, TradingExposure):
                raise TypeError("Duration measures require a TradingExposure reference")
            return Fraction(getattr(item, measure) // timedelta.resolution)
        raise ValueError(f"Unknown exposure measure {measure!r}")

    numerator = amount(exposure)
    if isinstance(reference_exposure, TradingExposure):
        denominator = amount(reference_exposure)
    elif isinstance(reference_exposure, bool) or not isinstance(
        reference_exposure, (int, float, Decimal, Fraction)
    ):
        raise TypeError("Expected a numeric reference or TradingExposure")
    else:
        try:
            denominator = Fraction(str(reference_exposure))
        except ValueError as exc:
            raise ValueError("Reference exposure must be finite") from exc
    if denominator <= 0:
        raise ValueError("Reference exposure must be positive")
    ratio = numerator / denominator
    return Decimal(ratio.numerator) / ratio.denominator
