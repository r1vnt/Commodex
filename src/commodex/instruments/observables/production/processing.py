"""Industrial commodity processing output observations (Section 19.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .types import (
    ProductionBasisKind,
    ProductionCategory,
    ProductionMeasurementKind,
    ProductionObservation,
)

__all__ = ("create_processing_output",)


def create_processing_output(
    production_id: str,
    *,
    asset_id: str,
    commodity: str,
    value: Decimal | int | str,
    unit: str = "t",
    basis_kind: ProductionBasisKind | str = ProductionBasisKind.ACTUAL,
    **kwargs: Any,
) -> ProductionObservation:
    """Create an industrial processing (smelting, crushing, petchem, gas processing) output observation."""
    kwargs.pop("category", None)
    return ProductionObservation(
        production_id=production_id,
        asset_id=asset_id,
        commodity=commodity,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=ProductionCategory.PROCESSING,
        basis_kind=basis_kind,
        measurement_kind=kwargs.pop("measurement_kind", ProductionMeasurementKind.VOLUME),
        **kwargs,
    )
