"""Industrial plant output and nameplate theoretical capacity observations (Section 19.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .types import (
    ProductionBasisKind,
    ProductionCategory,
    ProductionMeasurementKind,
    ProductionObservation,
)

__all__ = (
    "create_plant_output",
    "create_nameplate_capacity",
)


def create_plant_output(
    production_id: str,
    *,
    asset_id: str,
    commodity: str,
    value: Decimal | int | str,
    unit: str,
    basis_kind: ProductionBasisKind | str = ProductionBasisKind.ACTUAL,
    measurement_kind: ProductionMeasurementKind | str = ProductionMeasurementKind.VOLUME,
    **kwargs: Any,
) -> ProductionObservation:
    """Create a general plant output observation."""
    kwargs.pop("category", None)
    return ProductionObservation(
        production_id=production_id,
        asset_id=asset_id,
        commodity=commodity,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=ProductionCategory.PLANT_OUTPUT,
        basis_kind=basis_kind,
        measurement_kind=measurement_kind,
        **kwargs,
    )


def create_nameplate_capacity(
    production_id: str,
    *,
    asset_id: str,
    commodity: str,
    value: Decimal | int | str,
    unit: str,
    measurement_kind: ProductionMeasurementKind | str = ProductionMeasurementKind.RATE,
    **kwargs: Any,
) -> ProductionObservation:
    """Create a maximum theoretical nameplate capacity observation (distinct from actual and forecast output)."""
    kwargs.pop("category", None)
    kwargs.pop("basis_kind", None)
    return ProductionObservation(
        production_id=production_id,
        asset_id=asset_id,
        commodity=commodity,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=ProductionCategory.PLANT_OUTPUT,
        basis_kind=ProductionBasisKind.THEORETICAL_CAPACITY,
        measurement_kind=measurement_kind,
        **kwargs,
    )
