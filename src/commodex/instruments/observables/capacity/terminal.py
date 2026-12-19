"""LNG, oil, and bulk terminal capacity constructors (Section 21)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .types import (
    CapacityAssetKind,
    CapacityCategory,
    CapacityDimensionKind,
    CapacityObservation,
)

__all__ = ("create_terminal_capacity",)


def create_terminal_capacity(
    capacity_id: str,
    *,
    terminal_id: str,
    value: Decimal | int | str,
    unit: str,
    dimension_kind: CapacityDimensionKind | str = CapacityDimensionKind.THROUGHPUT_RATE,
    category: CapacityCategory | str = CapacityCategory.TECHNICAL,
    commodity: str = "lng",
    **kwargs: Any,
) -> CapacityObservation:
    """Create a terminal send-out, loading (throughput rate), or tankage (stock) :class:`CapacityObservation`."""
    kwargs.pop("asset_kind", None)
    return CapacityObservation(
        capacity_id=capacity_id,
        asset_id=terminal_id,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=category,
        dimension_kind=dimension_kind,
        asset_kind=CapacityAssetKind.TERMINAL,
        commodity=commodity,
        **kwargs,
    )
