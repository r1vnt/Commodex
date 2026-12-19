"""Storage stock capacity vs injection/withdrawal throughput-rate capacity constructors (Section 21.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .types import (
    CapacityAssetKind,
    CapacityCategory,
    CapacityDimensionKind,
    CapacityObservation,
)

__all__ = (
    "create_storage_stock_capacity",
    "create_storage_rate_capacity",
)


def create_storage_stock_capacity(
    capacity_id: str,
    *,
    facility_id: str,
    value: Decimal | int | str,
    unit: str = "MWh",
    category: CapacityCategory | str = CapacityCategory.TECHNICAL,
    commodity: str = "natural_gas",
    **kwargs: Any,
) -> CapacityObservation:
    """Create a storage **stock** capacity observation (e.g. working gas volume in MWh, m^3, or bbl)."""
    kwargs.pop("asset_kind", None)
    kwargs.pop("dimension_kind", None)
    return CapacityObservation(
        capacity_id=capacity_id,
        asset_id=facility_id,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=category,
        dimension_kind=CapacityDimensionKind.STOCK,
        asset_kind=CapacityAssetKind.STORAGE,
        commodity=commodity,
        **kwargs,
    )


def create_storage_rate_capacity(
    capacity_id: str,
    *,
    facility_id: str,
    value: Decimal | int | str,
    unit: str = "MWh/d",
    direction: str = "injection",
    category: CapacityCategory | str = CapacityCategory.TECHNICAL,
    commodity: str = "natural_gas",
    **kwargs: Any,
) -> CapacityObservation:
    """Create a storage **throughput-rate** capacity observation (injection or withdrawal rate)."""
    kwargs.pop("asset_kind", None)
    kwargs.pop("dimension_kind", None)
    return CapacityObservation(
        capacity_id=capacity_id,
        asset_id=facility_id,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=category,
        dimension_kind=CapacityDimensionKind.THROUGHPUT_RATE,
        asset_kind=CapacityAssetKind.STORAGE,
        commodity=commodity,
        direction=direction,
        **kwargs,
    )
