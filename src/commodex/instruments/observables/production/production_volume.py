"""Volume/quantity-denominated production observations (bbl, MWh, t, oz_t, Section 19)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .types import (
    ProductionBasisKind,
    ProductionMeasurementKind,
    ProductionObservation,
)

__all__ = ("create_production_volume",)


def create_production_volume(
    production_id: str,
    *,
    asset_id: str,
    commodity: str,
    value: Decimal | int | str,
    unit: str,
    basis_kind: ProductionBasisKind | str = ProductionBasisKind.ACTUAL,
    **kwargs: Any,
) -> ProductionObservation:
    """Create a volume/quantity-denominated :class:`ProductionObservation` (``ProductionMeasurementKind.VOLUME``)."""
    kwargs.pop("measurement_kind", None)
    return ProductionObservation(
        production_id=production_id,
        asset_id=asset_id,
        commodity=commodity,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        basis_kind=basis_kind,
        measurement_kind=ProductionMeasurementKind.VOLUME,
        **kwargs,
    )
