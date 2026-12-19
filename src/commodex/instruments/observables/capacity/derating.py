"""Temporarily derated capacity observation constructors (Section 21.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .types import CapacityCategory, CapacityDimensionKind, CapacityObservation

__all__ = ("create_derated_capacity",)


def create_derated_capacity(
    capacity_id: str,
    *,
    asset_id: str,
    value: Decimal | int | str,
    unit: str,
    derating_reason: str | None = None,
    dimension_kind: CapacityDimensionKind | str = CapacityDimensionKind.THROUGHPUT_RATE,
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> CapacityObservation:
    """Create a derated capacity observation representing temporarily reduced capacity."""
    kwargs.pop("category", None)
    merged = dict(metadata or {})
    if derating_reason is not None:
        merged["derating_reason"] = derating_reason
    return CapacityObservation(
        capacity_id=capacity_id,
        asset_id=asset_id,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=CapacityCategory.DERATED,
        dimension_kind=dimension_kind,
        metadata=merged,
        **kwargs,
    )
