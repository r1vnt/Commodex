"""Time bucketing (intraday, daily, weekly, monthly, quarterly, seasonal, calendar-year, custom) for cashflows."""

from __future__ import annotations

import calendar as pycal
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from ...specifications.identifiers import _text
from .enums import TimeBucketGranularity

__all__ = (
    "CustomDateBucket",
    "TimeBucket",
    "assign_time_bucket",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class CustomDateBucket:
    """User-defined inclusive date range bucket ``[start_date, end_date]``."""

    bucket_id: str
    start_date: date
    end_date: date
    label: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "bucket_id", _text(self.bucket_id, "bucket_id"))
        if type(self.start_date) is not date or type(self.end_date) is not date:
            raise TypeError("CustomDateBucket bounds must be datetime.date instances")
        if self.end_date < self.start_date:
            raise ValueError("CustomDateBucket.end_date cannot precede start_date")

    def contains(self, d: date) -> bool:
        return self.start_date <= d <= self.end_date


@dataclass(frozen=True, slots=True, kw_only=True)
class TimeBucket:
    """Resolved time bucket key with exact inclusive date bounds (and optional intraday slot)."""

    granularity: TimeBucketGranularity
    bucket_id: str
    start_date: date
    end_date: date
    slot_hour_utc: int | None = None
    slot_minute_utc: int | None = None


def assign_time_bucket(
    target_date: date | None,
    granularity: TimeBucketGranularity | str,
    *,
    timestamp_utc: datetime | None = None,
    intraday_interval_minutes: int = 60,
    summer_start_month: int = 4,
    winter_start_month: int = 10,
    custom_buckets: Sequence[CustomDateBucket] = (),
) -> TimeBucket | None:
    """Map a payment date (or UTC timestamp for intraday) to a deterministic :class:`TimeBucket`."""
    g = granularity if isinstance(granularity, TimeBucketGranularity) else TimeBucketGranularity(str(granularity))

    if g is TimeBucketGranularity.INTRADAY:
        if intraday_interval_minutes <= 0 or 1440 % intraday_interval_minutes != 0:
            raise ValueError("intraday_interval_minutes must positively divide 1440")
        if timestamp_utc is not None:
            if timestamp_utc.tzinfo is None:
                raise ValueError("timestamp_utc must be timezone-aware")
            utc_dt = timestamp_utc.astimezone(timezone.utc)
            d = utc_dt.date()
            total_mins = utc_dt.hour * 60 + utc_dt.minute
            slot_start = (total_mins // intraday_interval_minutes) * intraday_interval_minutes
            hh, mm = divmod(slot_start, 60)
            return TimeBucket(
                granularity=g,
                bucket_id=f"{d.isoformat()}T{hh:02d}:{mm:02d}Z",
                start_date=d,
                end_date=d,
                slot_hour_utc=hh,
                slot_minute_utc=mm,
            )
        if target_date is None:
            return None
        return TimeBucket(
            granularity=g,
            bucket_id=f"{target_date.isoformat()}T00:00Z",
            start_date=target_date,
            end_date=target_date,
            slot_hour_utc=0,
            slot_minute_utc=0,
        )

    if target_date is None:
        return None
    if type(target_date) is not date:
        raise TypeError("target_date must be a datetime.date or None")

    if g is TimeBucketGranularity.DAILY:
        return TimeBucket(
            granularity=g,
            bucket_id=target_date.isoformat(),
            start_date=target_date,
            end_date=target_date,
        )

    if g is TimeBucketGranularity.WEEKLY:
        iso_year, iso_week, iso_dow = target_date.isocalendar()
        week_start = target_date - timedelta(days=iso_dow - 1)
        week_end = week_start + timedelta(days=6)
        return TimeBucket(
            granularity=g,
            bucket_id=f"{iso_year}-W{iso_week:02d}",
            start_date=week_start,
            end_date=week_end,
        )

    if g is TimeBucketGranularity.MONTHLY:
        last_day = pycal.monthrange(target_date.year, target_date.month)[1]
        return TimeBucket(
            granularity=g,
            bucket_id=f"{target_date.year}-{target_date.month:02d}",
            start_date=date(target_date.year, target_date.month, 1),
            end_date=date(target_date.year, target_date.month, last_day),
        )

    if g is TimeBucketGranularity.QUARTERLY:
        q = (target_date.month - 1) // 3 + 1
        start_m = (q - 1) * 3 + 1
        end_m = start_m + 2
        last_day = pycal.monthrange(target_date.year, end_m)[1]
        return TimeBucket(
            granularity=g,
            bucket_id=f"{target_date.year}-Q{q}",
            start_date=date(target_date.year, start_m, 1),
            end_date=date(target_date.year, end_m, last_day),
        )

    if g is TimeBucketGranularity.SEASONAL:
        if not (1 <= summer_start_month < winter_start_month <= 12):
            raise ValueError("Require 1 <= summer_start_month < winter_start_month <= 12")
        if summer_start_month <= target_date.month < winter_start_month:
            end_m = winter_start_month - 1
            last_day = pycal.monthrange(target_date.year, end_m)[1]
            return TimeBucket(
                granularity=g,
                bucket_id=f"{target_date.year}-SUMMER",
                start_date=date(target_date.year, summer_start_month, 1),
                end_date=date(target_date.year, end_m, last_day),
            )
        # Winter season spans from winter_start_month of start_year through (summer_start_month - 1) of start_year + 1
        start_year = target_date.year if target_date.month >= winter_start_month else target_date.year - 1
        end_year = start_year + 1
        end_m = summer_start_month - 1
        if end_m == 0:
            end_m = 12
            end_year = start_year
        last_day = pycal.monthrange(end_year, end_m)[1]
        return TimeBucket(
            granularity=g,
            bucket_id=f"{start_year}-WINTER",
            start_date=date(start_year, winter_start_month, 1),
            end_date=date(end_year, end_m, last_day),
        )

    if g is TimeBucketGranularity.CALENDAR_YEAR:
        return TimeBucket(
            granularity=g,
            bucket_id=f"{target_date.year}",
            start_date=date(target_date.year, 1, 1),
            end_date=date(target_date.year, 12, 31),
        )

    if g is TimeBucketGranularity.CUSTOM:
        if not custom_buckets:
            raise ValueError("CUSTOM time bucket granularity requires non-empty custom_buckets")
        for cb in custom_buckets:
            if cb.contains(target_date):
                return TimeBucket(
                    granularity=g,
                    bucket_id=cb.bucket_id,
                    start_date=cb.start_date,
                    end_date=cb.end_date,
                )
        return None

    raise ValueError(f"Unsupported TimeBucketGranularity: {g!r}")  # pragma: no cover
