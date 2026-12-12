"""Contractual publication timing derivation for price assessments and fixings."""

from __future__ import annotations

from datetime import date, time, timedelta
from typing import Any

from .. import business_days as bd
from ..types import LocalTimestamp, UTCTimestamp


def expected_publication_timestamp(
    reference_date: date,
    *,
    local_publication_time: time,
    timezone: str = "UTC",
    publication_lag_days: int = 0,
    publication_lag: timedelta = timedelta(),
    calendar: Any = None,
    as_of: UTCTimestamp | None = None,
    ambiguous: str = "raise",
    nonexistent: str = "shift_forward",
) -> UTCTimestamp:
    """Derive expected publication timestamp from adjusted reference date, local time, and lag.

    If ``publication_lag_days`` is nonzero and ``calendar`` is supplied, advances by
    good business days on ``calendar``; otherwise advances by calendar days. Exact
    elapsed ``publication_lag`` (timedelta) is then added after timezone localisation.
    """
    if type(reference_date) is not date:
        raise TypeError("reference_date must be an exact datetime.date.")
    if (
        type(local_publication_time) is not time
        or local_publication_time.tzinfo is not None
    ):
        raise TypeError(
            "local_publication_time must be a timezone-naive datetime.time."
        )
    if type(publication_lag_days) is not int or publication_lag_days < 0:
        raise ValueError("publication_lag_days must be a non-negative integer.")
    if not isinstance(publication_lag, timedelta) or publication_lag < timedelta():
        raise ValueError("publication_lag must be a non-negative timedelta.")

    if publication_lag_days == 0:
        pub_date = reference_date
    elif calendar is not None:
        shifted = bd.add_business_days(
            reference_date, publication_lag_days, calendar, as_of=as_of
        )
        pub_date = shifted.value if hasattr(shifted, "value") else shifted
    else:
        pub_date = reference_date + timedelta(days=publication_lag_days)

    utc_dt = LocalTimestamp.from_parts(
        pub_date, local_publication_time, timezone
    ).to_utc(
        ambiguous=ambiguous,
        nonexistent=nonexistent,
    )
    if publication_lag:
        return UTCTimestamp(utc_dt.value + publication_lag)
    return utc_dt


__all__ = ("expected_publication_timestamp",)
