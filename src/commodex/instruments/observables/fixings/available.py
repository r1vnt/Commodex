"""Available fixing queries — observations supplied by providers (Section 30.1 & 30.4)."""

from __future__ import annotations

from .fixing_record import FixingRecord
from .fixing_series import FixingSeries

__all__ = (
    "get_available_fixings",
)


def get_available_fixings(series: FixingSeries) -> tuple[FixingRecord, ...]:
    """Return all provider-supplied :class:`FixingRecord` objects available across ``series``."""
    if not isinstance(series, FixingSeries):
        raise TypeError("series must be a FixingSeries")
    out: list[FixingRecord] = []
    for entry in series.entries:
        out.extend(entry.available_records)
    return tuple(out)
