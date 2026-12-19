"""Final fixing queries and final-availability checks (Section 30.1 & 30.4)."""

from __future__ import annotations

from .fixing_record import FixingRecord
from .fixing_series import FixingSeries

__all__ = (
    "get_final_fixings",
    "is_final_fixing_available",
)


def get_final_fixings(series: FixingSeries) -> tuple[FixingRecord, ...]:
    """Return all accepted final/corrected/substituted :class:`FixingRecord` objects."""
    if not isinstance(series, FixingSeries):
        raise TypeError("series must be a FixingSeries")
    return tuple(
        entry.accepted_record
        for entry in series.entries
        if entry.is_final and entry.accepted_record is not None
    )


def is_final_fixing_available(series: FixingSeries) -> bool:
    """Return True if and only if EVERY expected requirement in ``series`` has an accepted FINAL fixing."""
    if not isinstance(series, FixingSeries):
        raise TypeError("series must be a FixingSeries")
    if not series.entries:
        return False
    return all(entry.is_final for entry in series.entries)
