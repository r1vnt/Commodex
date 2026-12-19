"""Preliminary fixing queries and promotion to final (Section 30.1)."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from ..enums import ObservationStatus
from .enums import FixingClassification
from .fixing_record import FixingRecord
from .fixing_series import FixingSeries
from .types import _opt_utc

__all__ = (
    "get_preliminary_fixings",
    "promote_preliminary_to_final",
)


def get_preliminary_fixings(series: FixingSeries) -> tuple[FixingRecord, ...]:
    """Return all accepted :class:`FixingRecord` objects that are currently preliminary/provisional."""
    if not isinstance(series, FixingSeries):
        raise TypeError("series must be a FixingSeries")
    return tuple(
        entry.accepted_record
        for entry in series.entries
        if entry.is_preliminary and entry.accepted_record is not None
    )


def promote_preliminary_to_final(
    preliminary: FixingRecord,
    *,
    final_fixing_id: str,
    finalised_at: datetime | None = None,
) -> FixingRecord:
    """Create a final :class:`FixingRecord` superseding a preliminary record without mutating the original."""
    if not isinstance(preliminary, FixingRecord):
        raise TypeError("preliminary must be a FixingRecord")
    if not preliminary.is_preliminary:
        raise ValueError(f"Fixing {preliminary.fixing_id!r} is not preliminary")
    fin_ts = _opt_utc(finalised_at, "finalised_at")
    return replace(
        preliminary,
        fixing_id=final_fixing_id,
        classification=FixingClassification.FINAL,
        status=ObservationStatus.FINAL,
        published_at=fin_ts or preliminary.published_at,
        available_at=fin_ts or preliminary.available_at,
        revision=preliminary.revision + 1,
        supersedes_fixing_id=preliminary.fixing_id,
    )
