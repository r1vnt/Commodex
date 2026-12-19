"""Power generation unit capacity constructors (Section 21)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .types import (
    CapacityAssetKind,
    CapacityCategory,
    CapacityDimensionKind,
    CapacityObservation,
)

__all__ = ("create_generation_capacity",)


def create_generation_capacity(
    capacity_id: str,
    *,
    unit_id: str,
    value: Decimal | int | str,
    unit: str = "MW",
    category: CapacityCategory | str = CapacityCategory.TECHNICAL,
    **kwargs: Any,
) -> CapacityObservation:
    """Create a power-plant generation throughput-rate :class:`CapacityObservation`."""
    kwargs.pop("asset_kind", None)
    kwargs.pop("dimension_kind", None)
    kwargs.setdefault("commodity", "electricity")
    return CapacityObservation(
        capacity_id=capacity_id,
        asset_id=unit_id,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=category,
        dimension_kind=CapacityDimensionKind.THROUGHPUT_RATE,
        asset_kind=CapacityAssetKind.GENERATION,
        **kwargs,
    )
