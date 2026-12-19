"""Rejected fixing queries (Section 30.1)."""

from __future__ import annotations

from .fixing_series import FixingSeries, RejectedCandidate, ResolvedFixingEntry

__all__ = (
    "get_rejected_fixings",
    "get_rejected_entries",
)


def get_rejected_entries(series: FixingSeries) -> tuple[ResolvedFixingEntry, ...]:
    """Return entries where supplied fixings were rejected and no valid fixing was accepted."""
    if not isinstance(series, FixingSeries):
        raise TypeError("series must be a FixingSeries")
    return tuple(entry for entry in series.entries if entry.is_rejected)


def get_rejected_fixings(series: FixingSeries) -> tuple[RejectedCandidate, ...]:
    """Return all rejected fixing candidates and their structured rejection reasons across ``series``."""
    if not isinstance(series, FixingSeries):
        raise TypeError("series must be a FixingSeries")
    out: list[RejectedCandidate] = []
    for entry in series.entries:
        out.extend(entry.rejected_candidates)
    return tuple(out)
