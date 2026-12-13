"""Core expiry queries: get_expiry(), get_time_to_expiry(), and is_expired() (Section 9.3)."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from ....core.calendar.types import UTCTimestamp
from ..types import TemporalPoint, _temporal_point
from .types import ExpiryRecord

__all__ = (
    "get_expiry",
    "get_time_to_expiry",
    "is_expired",
)


def get_expiry(record: ExpiryRecord) -> TemporalPoint | None:
    """Return the contractual expiry point (retaining date-only vs. timestamp precision)."""
    if not isinstance(record, ExpiryRecord):
        raise TypeError("record must be an ExpiryRecord")
    return record.expiry_at


def get_time_to_expiry(
    record: ExpiryRecord,
    reference_time: date | datetime | UTCTimestamp,
    *,
    clamp_non_negative: bool = False,
) -> timedelta:
    """Compute exact ``timedelta`` remaining until expiry without fabricating midnight on date-only expiries."""
    if not isinstance(record, ExpiryRecord):
        raise TypeError("record must be an ExpiryRecord")
    exp = record.expiry_at
    if exp is None:
        raise ValueError(f"Instrument {record.instrument_id!r} has no expiry_at defined")
    ref = _temporal_point(reference_time, "reference_time")
    assert ref is not None

    if type(exp) is date and type(ref) is date:
        delta = timedelta(days=(exp - ref).days)
    elif isinstance(exp, UTCTimestamp) and isinstance(ref, UTCTimestamp):
        delta = exp.value - ref.value
    else:
        raise TypeError(
            "Cannot compute exact time to expiry across mismatched date-only and timestamp precisions; "
            "supply matching precision or an explicit cutoff timestamp."
        )
    if clamp_non_negative and delta < timedelta(0):
        return timedelta(0)
    return delta


def is_expired(
    record: ExpiryRecord,
    *,
    as_of: date | datetime | UTCTimestamp | None = None,
) -> bool:
    """Return True if expiry has occurred (confirmed or at/past expiry_at).

    Note: ``is_expired(record) == True`` does NOT imply settled, terminated, or completed.
    """
    if not isinstance(record, ExpiryRecord):
        raise TypeError("record must be an ExpiryRecord")
    if record.is_expired_confirmed:
        return True
    if as_of is None or record.expiry_at is None:
        return False
    ref = _temporal_point(as_of, "as_of")
    assert ref is not None
    exp = record.expiry_at
    if type(exp) is date and type(ref) is date:
        return ref >= exp
    if isinstance(exp, UTCTimestamp) and isinstance(ref, UTCTimestamp):
        return ref >= exp
    ref_day = ref if type(ref) is date else ref.value.date()
    exp_day = exp if type(exp) is date else exp.value.date()
    return ref_day >= exp_day
