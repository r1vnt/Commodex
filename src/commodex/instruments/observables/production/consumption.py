"""Feedstock and fuel consumption observations for tolling agreements (Section 19.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .types import (
    ProductionBasisKind,
    ProductionCategory,
    ProductionMeasurementKind,
    ProductionObservation,
)

__all__ = ("create_feedstock_consumption",)


def create_feedstock_consumption(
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
    """Create a feedstock/fuel consumption observation for tolling and conversion contracts."""
    kwargs.pop("category", None)
    return ProductionObservation(
        production_id=production_id,
        asset_id=asset_id,
        commodity=commodity,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=ProductionCategory.FEEDSTOCK_CONSUMPTION,
        basis_kind=basis_kind,
        measurement_kind=measurement_kind,
        **kwargs,
    )
