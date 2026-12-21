"""Contractual publication timing derivation for price assessments and fixings."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from datetime import timezone as dt_timezone
from typing import Any

from ..business_days import add_business_days
from ..types import LocalTimestamp, UTCTimestamp

# Reusable zero-duration constant to avoid per-call timedelta() allocations.
_ZERO_TIMEDELTA = timedelta(0)
_UTC = dt_timezone.utc
_DATE_FROMORDINAL = date.fromordinal
_DATETIME_COMBINE = datetime.combine


def expected_publication_timestamp(reference_date: date, *, local_publication_time: time, timezone: str = "UTC", publication_lag_days: int = 0, publication_lag: timedelta = _ZERO_TIMEDELTA, calendar: Any = None, as_of: UTCTimestamp | None = None, ambiguous: str = "raise", nonexistent: str = "shift_forward",) -> UTCTimestamp:
    """Derive expected publication timestamp from adjusted reference date, local time, and lag.

    If ``publication_lag_days`` is nonzero and ``calendar`` is supplied, advances by
    good business days on ``calendar``; otherwise advances by calendar days. Exact
    elapsed ``publication_lag`` (timedelta) is then added after timezone localisation.
    """
    # Strict type checks matching exact stdlib date and naive time invariants.
    if type(reference_date) is not date:
        raise TypeError("reference_date must be an exact datetime.date.")
    if (type(local_publication_time) is not time or local_publication_time.tzinfo is not None):
        raise TypeError("local_publication_time must be a timezone-naive datetime.time.")
    if type(publication_lag_days) is not int or publication_lag_days < 0:
        raise ValueError("publication_lag_days must be a non-negative integer.")
    
    # Fast identity check skips isinstance() and comparison on the common default path.
    if publication_lag is not _ZERO_TIMEDELTA and (not isinstance(publication_lag, timedelta) or publication_lag < _ZERO_TIMEDELTA):
        raise ValueError("publication_lag must be a non-negative timedelta.")

    # Resolve the target publication date.
    if publication_lag_days == 0:
        pub_date = reference_date
    elif calendar is not None:
        shifted = add_business_days(reference_date, publication_lag_days, calendar, as_of=as_of)
        # Single lookup instead of hasattr() followed by getattr().
        pub_date = getattr(shifted, "value", shifted)
    else:
        # Ordinal addition avoids allocating a temporary timedelta object.
        pub_date = _DATE_FROMORDINAL(reference_date.toordinal() + publication_lag_days)

    # Fast path for UTC with default DST flags: skip LocalTimestamp allocation and TZ lookup.
    if (timezone == "UTC" and ambiguous == "raise" and nonexistent == "shift_forward"):
        dt = _DATETIME_COMBINE(pub_date, local_publication_time, _UTC)
        if publication_lag:
            dt = dt + publication_lag
        return UTCTimestamp(dt)

    # General path: localise in the target timezone and convert to UTC.
    utc_dt = LocalTimestamp.from_parts(pub_date, local_publication_time, timezone).to_utc(ambiguous=ambiguous, nonexistent=nonexistent,)
    if publication_lag:
        return UTCTimestamp(utc_dt.value + publication_lag)
    return utc_dt


__all__ = ("expected_publication_timestamp",)