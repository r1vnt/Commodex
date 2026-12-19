"""DEFER missing-data policy retaining unresolved requirements as pending (Section 39.1)."""

from __future__ import annotations

from collections.abc import Sequence

from .types import (
    DataSlot,
    MissingDataStrategy,
    ResolvedDataPoint,
    ValueResolutionCategory,
    _observed_point,
)

__all__ = ("apply_defer_policy",)


def apply_defer_policy(slots: Sequence[DataSlot]) -> tuple[ResolvedDataPoint, ...]:
    """Retain every missing slot as ``UNRESOLVED_MISSING`` with ``is_pending=True`` (never fabricates values)."""
    out: list[ResolvedDataPoint] = []
    for s in slots:
        if not s.is_missing:
            out.append(_observed_point(s))
        else:
            out.append(
                ResolvedDataPoint(
                    slot_id=s.slot_id,
                    observable_reference=s.observable_reference,
                    timestamp=s.timestamp,
                    value=None,
                    unit=s.unit,
                    currency=s.currency,
                    resolution_category=ValueResolutionCategory.UNRESOLVED_MISSING,
                    strategy_applied=MissingDataStrategy.DEFER,
                    is_pending=True,
                    reason="Requirement deferred as pending until observation becomes available",
                    metadata=s.metadata,
                )
            )
    return tuple(out)
