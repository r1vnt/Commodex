"""Upstream oil, natural gas, and mining extraction production observations (Section 19.1)."""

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
    "create_oil_production",
    "create_gas_production",
    "create_mining_output",
)


def create_oil_production(
    production_id: str,
    *,
    asset_id: str,
    value: Decimal | int | str,
    unit: str = "bbl",
    basis_kind: ProductionBasisKind | str = ProductionBasisKind.ACTUAL,
    measurement_kind: ProductionMeasurementKind | str = ProductionMeasurementKind.VOLUME,
    **kwargs: Any,
) -> ProductionObservation:
    """Create a crude-oil production observation (offtake and royalty agreements)."""
    kwargs.pop("category", None)
    kwargs.setdefault("commodity", "crude_oil")
    return ProductionObservation(
        production_id=production_id,
        asset_id=asset_id,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=ProductionCategory.OIL_PRODUCTION,
        basis_kind=basis_kind,
        measurement_kind=measurement_kind,
        **kwargs,
    )


def create_gas_production(
    production_id: str,
    *,
    asset_id: str,
    value: Decimal | int | str,
    unit: str = "MMBtu",
    basis_kind: ProductionBasisKind | str = ProductionBasisKind.ACTUAL,
    measurement_kind: ProductionMeasurementKind | str = ProductionMeasurementKind.VOLUME,
    **kwargs: Any,
) -> ProductionObservation:
    """Create a natural-gas extraction observation (supply and production-linked contracts)."""
    kwargs.pop("category", None)
    kwargs.setdefault("commodity", "natural_gas")
    return ProductionObservation(
        production_id=production_id,
        asset_id=asset_id,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=ProductionCategory.GAS_PRODUCTION,
        basis_kind=basis_kind,
        measurement_kind=measurement_kind,
        **kwargs,
    )


def create_mining_output(
    production_id: str,
    *,
    asset_id: str,
    commodity: str,
    value: Decimal | int | str,
    unit: str = "t",
    basis_kind: ProductionBasisKind | str = ProductionBasisKind.ACTUAL,
    measurement_kind: ProductionMeasurementKind | str = ProductionMeasurementKind.VOLUME,
    **kwargs: Any,
) -> ProductionObservation:
    """Create a mining output observation (metal streaming and offtake agreements)."""
    kwargs.pop("category", None)
    return ProductionObservation(
        production_id=production_id,
        asset_id=asset_id,
        commodity=commodity,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=ProductionCategory.MINING_OUTPUT,
        basis_kind=basis_kind,
        measurement_kind=measurement_kind,
        **kwargs,
    )
