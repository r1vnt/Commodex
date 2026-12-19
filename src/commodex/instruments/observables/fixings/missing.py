"""Missing fixing queries — past-due required observations unavailable from providers (Section 30.1 & 30.4)."""

from __future__ import annotations

from .fixing_requirement import FixingRequirement
from .fixing_series import FixingSeries

__all__ = (
    "get_missing_fixings",
)


def get_missing_fixings(series: FixingSeries) -> tuple[FixingRequirement, ...]:
    """Return all :class:`FixingRequirement` items that are due but missing."""
    if not isinstance(series, FixingSeries):
        raise TypeError("series must be a FixingSeries")
    return tuple(entry.requirement for entry in series.entries if entry.is_missing)
