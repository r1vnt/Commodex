"""High-resolution exposure on half-open, timezone-aware timestamp windows."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction
from zoneinfo import ZoneInfo

from ...calendar.durations import wall_clock_duration
from ...calendar.enums import DurationBasis, SessionState
from ...calendar.sessions import SessionCalendar, session_intervals
from ...calendar.types import IntervalSet, TimeInterval, UTCTimestamp
from .delivery import _Source, _intervals, _mask, _weighted_microseconds
from .flow import FlowExposure, _decimal, _Number


__all__ = [
    "IntradayBasis",
    "IntradayResolution",
    "IntradayExposure",
    "intraday_exposure",
    "iter_intraday_intervals",
    "count_intraday_intervals",
]


class IntradayBasis(StrEnum):
    ELAPSED_TIME = DurationBasis.ELAPSED_TIME.value
    WALL_CLOCK_TIME = DurationBasis.WALL_CLOCK_TIME.value
    SCHEDULED_TIME = "scheduled_time"
    TRADING_TIME = DurationBasis.TRADING_TIME.value
    WEIGHTED_TIME = "weighted_time"


class IntradayResolution(StrEnum):
    SECOND = "1s"
    MINUTE = "1m"
    FIVE_MINUTES = "5m"
    FIFTEEN_MINUTES = "15m"
    THIRTY_MINUTES = "30m"
    HOUR = "1h"


_Instant = datetime | UTCTimestamp
_Resolution = IntradayResolution | str | timedelta
_Schedule = _Source | FlowExposure | IntervalSet | TimeInterval | Iterable[TimeInterval]


def _step(resolution: _Resolution) -> timedelta:
    if isinstance(resolution, timedelta):
        if resolution <= timedelta():
            raise ValueError("Resolution must be positive")
        return resolution
    token = IntradayResolution(resolution).value
    seconds = {"s": 1, "m": 60, "h": 3600}
    return timedelta(seconds=int(token[:-1]) * seconds[token[-1]])


def iter_intraday_intervals(
    start: _Instant, end: _Instant, resolution: _Resolution,
) -> Iterator[TimeInterval]:
    """Yield fixed elapsed UTC slots, retaining a final partial slot.

    Repeated local times remain distinct. No slots are created for skipped
    wall-clock readings. Use a positive timedelta for custom spacing.
    """
    domain = TimeInterval(start, end)
    step = _step(resolution)
    cursor = domain.start
    while cursor < domain.end:
        stop = domain.end if domain.end - cursor <= step else cursor + step
        yield TimeInterval(cursor, stop)
        cursor = stop


@dataclass(frozen=True, slots=True)
class IntradayExposure:
    """Measured time and its absolute window. Only wall time can be negative."""

    window: TimeInterval
    basis: IntradayBasis
    microseconds: Fraction

    def count(self, resolution: _Resolution) -> Decimal:
        """Equivalent units including fractional time, without per-slot rounding."""
        return _decimal(self.microseconds / (_step(resolution) // timedelta.resolution))

    @property
    def seconds(self) -> Decimal:
        return self.count(IntradayResolution.SECOND)

    @property
    def minutes(self) -> Decimal:
        return self.count(IntradayResolution.MINUTE)

    @property
    def hours(self) -> Decimal:
        return self.count(IntradayResolution.HOUR)

    @property
    def elapsed_hours(self) -> Decimal:
        """Absolute window length, independent of the selected basis."""
        return Decimal(self.window.duration // timedelta.resolution) / 3_600_000_000


def _scheduled(schedule: _Schedule) -> IntervalSet:
    if isinstance(schedule, FlowExposure):
        return IntervalSet(schedule.intervals)
    if isinstance(schedule, (IntervalSet, TimeInterval, Iterable)):
        return _mask(schedule)
    return IntervalSet(_intervals(schedule))


def intraday_exposure(
    start: _Instant,
    end: _Instant,
    *,
    basis: IntradayBasis | str = IntradayBasis.ELAPSED_TIME,
    timezone: str | ZoneInfo | None = None,
    schedule: _Schedule | None = None,
    calendar: SessionCalendar | None = None,
    as_of: _Instant | None = None,
    interruptions: Iterable[TimeInterval] = (),
    weights: Mapping[TimeInterval, _Number] | None = None,
) -> IntradayExposure:
    """Measure a UTC-normalised window using one explicit time basis.

    Wall time compares local readings. Scheduled and trading time measure
    eligible elapsed intervals. Weighted time integrates nonnegative shape
    factors over the schedule, or the full window when no schedule is given.
    Interruptions reduce only scheduled, trading and weighted exposure.
    """
    window = TimeInterval(start, end)
    mode = IntradayBasis(basis)
    excluded = _mask(interruptions)
    if timezone is not None and mode != IntradayBasis.WALL_CLOCK_TIME:
        raise ValueError("timezone selects the wall clock only")
    if (calendar is not None or as_of is not None) and mode != IntradayBasis.TRADING_TIME:
        raise ValueError("calendar and as_of apply only to trading time")
    if weights is not None and mode != IntradayBasis.WEIGHTED_TIME:
        raise ValueError("weights require weighted time")
    if schedule is not None and mode not in (
        IntradayBasis.SCHEDULED_TIME, IntradayBasis.WEIGHTED_TIME
    ):
        raise ValueError("schedule requires scheduled or weighted time")

    if mode in (IntradayBasis.ELAPSED_TIME, IntradayBasis.WALL_CLOCK_TIME):
        if not excluded.is_empty():
            raise ValueError("Interruptions require an eligible-time basis")
        duration = window.duration
        if mode == IntradayBasis.WALL_CLOCK_TIME:
            duration = wall_clock_duration(start, end, tz=timezone)
    else:
        if mode == IntradayBasis.TRADING_TIME:
            if calendar is None:
                raise ValueError("Trading time requires a session calendar")
            eligible = session_intervals(
                calendar, window.start, window.end, as_of=as_of,
                states=(SessionState.TRADING, SessionState.AUCTION),
            )
        elif schedule is not None:
            eligible = _scheduled(schedule).intersection(window)
        elif mode == IntradayBasis.SCHEDULED_TIME:
            raise ValueError("Scheduled time requires a schedule")
        else:
            eligible = IntervalSet((window,))
        active = eligible.difference(excluded)
        if mode == IntradayBasis.WEIGHTED_TIME:
            if not isinstance(weights, Mapping):
                raise TypeError("Weighted time requires a mapping of intervals to factors")
            return IntradayExposure(window, mode, _weighted_microseconds(active, weights))
        duration = active.total_duration()
    return IntradayExposure(window, mode, Fraction(duration // timedelta.resolution))


def count_intraday_intervals(
    start: _Instant, end: _Instant, resolution: _Resolution, **options
) -> Decimal:
    """Measure equivalent intervals for any intraday basis."""
    return intraday_exposure(start, end, **options).count(resolution)
