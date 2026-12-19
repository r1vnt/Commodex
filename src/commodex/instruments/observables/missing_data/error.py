"""Strict ERROR missing-data policy (default for contractual fixings) (Section 39.1 & 39.2)."""

from __future__ import annotations

from collections.abc import Sequence

from .types import (
    DataSlot,
    MissingDataError,
    ResolvedDataPoint,
    _observed_point,
)

__all__ = ("apply_error_policy",)


def apply_error_policy(slots: Sequence[DataSlot]) -> tuple[ResolvedDataPoint, ...]:
    """Reject any unresolved missing observation by raising :class:`MissingDataError` (Section 39.1)."""
    seq = tuple(slots)
    missing = [s.slot_id for s in seq if s.is_missing]
    if missing:
        raise MissingDataError(
            f"Unresolved missing required observations ({len(missing)}): {', '.join(missing)}"
        )
    return tuple(_observed_point(s) for s in seq)
