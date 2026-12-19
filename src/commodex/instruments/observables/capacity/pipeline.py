"""Pipeline transport throughput-rate capacity constructors (Section 21)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .types import (
    CapacityAssetKind,
    CapacityCategory,
    CapacityDimensionKind,
    CapacityObservation,
)

__all__ = ("create_pipeline_capacity",)


def create_pipeline_capacity(
    capacity_id: str,
    *,
    pipeline_id: str,
    value: Decimal | int | str,
    unit: str,
    category: CapacityCategory | str = CapacityCategory.TECHNICAL,
    commodity: str = "natural_gas",
    **kwargs: Any,
) -> CapacityObservation:
    """Create a pipeline throughput-rate :class:`CapacityObservation`."""
    kwargs.pop("asset_kind", None)
    kwargs.pop("dimension_kind", None)
    return CapacityObservation(
        capacity_id=capacity_id,
        asset_id=pipeline_id,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=category,
        dimension_kind=CapacityDimensionKind.THROUGHPUT_RATE,
        asset_kind=CapacityAssetKind.PIPELINE,
        commodity=commodity,
        **kwargs,
    )
