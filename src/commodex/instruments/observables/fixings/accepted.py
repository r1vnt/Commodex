"""Accepted fixing queries and accepted-fixing records (Section 30.1 & 30.4)."""

from __future__ import annotations

from .fixing_record import FixingRecord
from .fixing_series import FixingSeries, ResolvedFixingEntry

__all__ = (
    "get_accepted_fixings",
    "get_accepted_entries",
)


def get_accepted_entries(series: FixingSeries) -> tuple[ResolvedFixingEntry, ...]:
    """Return all :class:`ResolvedFixingEntry` items whose fixing was accepted."""
    if not isinstance(series, FixingSeries):
        raise TypeError("series must be a FixingSeries")
    return tuple(entry for entry in series.entries if entry.is_accepted)


def get_accepted_fixings(series: FixingSeries) -> tuple[FixingRecord, ...]:
    """Return all accepted :class:`FixingRecord` objects in chronological requirement order."""
    if not isinstance(series, FixingSeries):
        raise TypeError("series must be a FixingSeries")
    return tuple(
        entry.accepted_record
        for entry in series.entries
        if entry.is_accepted and entry.accepted_record is not None
    )
