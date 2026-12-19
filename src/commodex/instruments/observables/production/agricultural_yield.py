"""Agricultural crop-yield observations for crop-linked contracts (Section 19.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .types import (
    ProductionBasisKind,
    ProductionCategory,
    ProductionMeasurementKind,
    ProductionObservation,
)

__all__ = ("create_agricultural_yield",)


def create_agricultural_yield(
    production_id: str,
    *,
    asset_id: str,
    commodity: str,
    value: Decimal | int | str,
    unit: str = "t/ha",
    crop_year: str | None = None,
    planted_area: Decimal | None = None,
    harvested_area: Decimal | None = None,
    basis_kind: ProductionBasisKind | str = ProductionBasisKind.ACTUAL,
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> ProductionObservation:
    """Create an agricultural crop-yield observation (e.g. ``t/ha`` or ``bu/acre``)."""
    kwargs.pop("category", None)
    kwargs.pop("measurement_kind", None)
    merged = dict(metadata or {})
    if crop_year is not None:
        merged["crop_year"] = crop_year
    if planted_area is not None:
        merged["planted_area"] = str(planted_area)
    if harvested_area is not None:
        merged["harvested_area"] = str(harvested_area)
    return ProductionObservation(
        production_id=production_id,
        asset_id=asset_id,
        commodity=commodity,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=ProductionCategory.AGRICULTURAL_YIELD,
        basis_kind=basis_kind,
        measurement_kind=ProductionMeasurementKind.YIELD_PER_AREA,
        metadata=merged,
        **kwargs,
    )
