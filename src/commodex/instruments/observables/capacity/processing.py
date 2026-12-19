"""Refinery, smelter, and industrial processing capacity constructors (Section 21)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .types import (
    CapacityAssetKind,
    CapacityCategory,
    CapacityDimensionKind,
    CapacityObservation,
)

__all__ = ("create_processing_capacity",)


def create_processing_capacity(
    capacity_id: str,
    *,
    plant_id: str,
    value: Decimal | int | str,
    unit: str,
    category: CapacityCategory | str = CapacityCategory.TECHNICAL,
    commodity: str | None = None,
    **kwargs: Any,
) -> CapacityObservation:
    """Create an industrial processing throughput-rate :class:`CapacityObservation`."""
    kwargs.pop("asset_kind", None)
    kwargs.pop("dimension_kind", None)
    return CapacityObservation(
        capacity_id=capacity_id,
        asset_id=plant_id,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=category,
        dimension_kind=CapacityDimensionKind.THROUGHPUT_RATE,
        asset_kind=CapacityAssetKind.PROCESSING,
        commodity=commodity,
        **kwargs,
    )
