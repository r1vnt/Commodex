"""Timezone alignment and DST-aware local-day sampling window construction (Section 29.2)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from ..types import ObservationWindow
from .types import SampleInput, _req_utc

__all__ = (
    "align_timestamp_to_timezone",
    "build_local_day_window",
    "group_samples_by_local_date",
)


def align_timestamp_to_timezone(timestamp: datetime, timezone_name: str) -> datetime:
    """Convert an aware timestamp into an explicit IANA timezone (DST-aware)."""
    utc_dt = _req_utc(timestamp, "timestamp")
    tz = ZoneInfo(timezone_name)
    return utc_dt.astimezone(tz)


def build_local_day_window(
    civil_date: date,
    timezone_name: str,
    *,
    day_start_time: time = time(0, 0),
) -> ObservationWindow:
    """Build exact UTC ``ObservationWindow`` for a local calendar/gas/power day (23h, 24h, or 25h across DST)."""
    if type(civil_date) is not date:
        raise TypeError("civil_date must be an exact civil date")
    if not isinstance(day_start_time, time) or day_start_time.tzinfo is not None:
        raise TypeError("day_start_time must be a naive local wall-clock time")
    tz = ZoneInfo(timezone_name)
    next_date = civil_date + timedelta(days=1)
    start_local = datetime.combine(civil_date, day_start_time, tzinfo=tz)
    end_local = datetime.combine(next_date, day_start_time, tzinfo=tz)
    return ObservationWindow(
        start=start_local.astimezone(timezone.utc),
        end=end_local.astimezone(timezone.utc),
    )


def group_samples_by_local_date(
    samples: Sequence[SampleInput],
    *,
    timezone_name: str,
) -> dict[date, tuple[SampleInput, ...]]:
    """Group aware UTC samples by their civil date in ``timezone_name``."""
    tz = ZoneInfo(timezone_name)
    grouped: dict[date, list[SampleInput]] = {}
    for s in sorted(samples, key=lambda x: x.timestamp):
        local_date = s.timestamp.astimezone(tz).date()
        grouped.setdefault(local_date, []).append(s)
    return {d: tuple(items) for d, items in sorted(grouped.items())}
