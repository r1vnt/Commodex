"""Publication lag specification and measurement (Section 36)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from ....core.calendar.types import UTCTimestamp
from .types import (
    _non_negative_timedelta,
    _req_utc,
    _timedelta_to_seconds_decimal,
)

__all__ = (
    "PublicationLagSpec",
    "PublicationLagMeasurement",
    "compute_expected_publication_time",
    "measure_publication_lag",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class PublicationLagSpec:
    """Contractual or administrator publication lag schedule.

    Supports either:
    - a relative elapsed offset from a reference timestamp (``fixed_offset``), or
    - a civil day offset plus explicit publication wall-clock time and timezone
      (``calendar_day_offset``, ``publication_time``, ``publication_timezone``).
    """

    fixed_offset: timedelta | None = None
    calendar_day_offset: int | None = None
    publication_time: time | None = None
    publication_timezone: str = "UTC"
    grace_period: timedelta = timedelta(0)

    def __post_init__(self) -> None:
        if self.fixed_offset is None and self.calendar_day_offset is None:
            raise ValueError("Provide either fixed_offset or calendar_day_offset")
        if self.fixed_offset is not None and self.calendar_day_offset is not None:
            raise ValueError("Specify either fixed_offset or calendar_day_offset, not both")
        if self.fixed_offset is not None:
            object.__setattr__(self, "fixed_offset", _non_negative_timedelta(self.fixed_offset, "fixed_offset"))
        if self.calendar_day_offset is not None:
            if isinstance(self.calendar_day_offset, bool) or not isinstance(self.calendar_day_offset, int):
                raise TypeError("calendar_day_offset must be an integer")
            if self.calendar_day_offset < 0:
                raise ValueError("calendar_day_offset must be non-negative")
            if self.publication_time is None or not isinstance(self.publication_time, time):
                raise TypeError("publication_time (datetime.time) is required with calendar_day_offset")
            if self.publication_time.tzinfo is not None:
                raise ValueError("publication_time must be a naive wall-clock time; set publication_timezone separately")
            ZoneInfo(self.publication_timezone)
        object.__setattr__(self, "grace_period", _non_negative_timedelta(self.grace_period, "grace_period"))


@dataclass(frozen=True, slots=True, kw_only=True)
class PublicationLagMeasurement:
    """Observed lag between a reference timestamp and actual availability."""

    reference_timestamp: datetime
    actual_available_at: datetime
    lag: timedelta
    lag_seconds: Decimal
    lag_hours: Decimal
    is_negative: bool


def compute_expected_publication_time(
    reference: date | datetime | UTCTimestamp,
    lag: PublicationLagSpec,
) -> datetime:
    """Compute the expected UTC publication timestamp for ``reference`` under ``lag``."""
    if not isinstance(lag, PublicationLagSpec):
        raise TypeError("lag must be a PublicationLagSpec")

    if lag.fixed_offset is not None:
        if isinstance(reference, (datetime, UTCTimestamp)):
            base_utc = _req_utc(reference, "reference")
        elif type(reference) is date:
            base_utc = datetime.combine(reference, time(0, 0), tzinfo=timezone.utc)
        else:
            raise TypeError("reference must be a date, aware datetime, or UTCTimestamp")
        return base_utc + lag.fixed_offset

    # Civil day offset + wall-clock time in publication_timezone -> UTC
    assert lag.calendar_day_offset is not None and lag.publication_time is not None
    if isinstance(reference, UTCTimestamp):
        ref_date = reference.value.date()
    elif isinstance(reference, datetime):
        ref_date = _req_utc(reference, "reference").date()
    elif type(reference) is date:
        ref_date = reference
    else:
        raise TypeError("reference must be a date, aware datetime, or UTCTimestamp")

    target_date = ref_date + timedelta(days=lag.calendar_day_offset)
    tz = ZoneInfo(lag.publication_timezone)
    local_dt = datetime.combine(target_date, lag.publication_time, tzinfo=tz)
    return local_dt.astimezone(timezone.utc)


def measure_publication_lag(
    reference_timestamp: datetime | UTCTimestamp,
    actual_available_at: datetime | UTCTimestamp,
) -> PublicationLagMeasurement:
    """Measure the exact elapsed lag between ``reference_timestamp`` and ``actual_available_at``."""
    ref_utc = _req_utc(reference_timestamp, "reference_timestamp")
    act_utc = _req_utc(actual_available_at, "actual_available_at")
    delta = act_utc - ref_utc
    secs = _timedelta_to_seconds_decimal(delta)
    return PublicationLagMeasurement(
        reference_timestamp=ref_utc,
        actual_available_at=act_utc,
        lag=delta,
        lag_seconds=secs,
        lag_hours=secs / Decimal("3600"),
        is_negative=delta < timedelta(0),
    )
