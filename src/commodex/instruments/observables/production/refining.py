"""Refinery output observations and yield calculations (Section 19.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from .base import ensure_actual_production
from .types import (
    ProductionBasisKind,
    ProductionCategory,
    ProductionMeasurementKind,
    ProductionObservation,
)

__all__ = (
    "create_refinery_output",
    "compute_refinery_yield",
)


def create_refinery_output(
    production_id: str,
    *,
    asset_id: str,
    commodity: str,
    value: Decimal | int | str,
    unit: str = "bbl",
    basis_kind: ProductionBasisKind | str = ProductionBasisKind.ACTUAL,
    **kwargs: Any,
) -> ProductionObservation:
    """Create a refinery product output observation."""
    kwargs.pop("category", None)
    return ProductionObservation(
        production_id=production_id,
        asset_id=asset_id,
        commodity=commodity,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=ProductionCategory.REFINING,
        basis_kind=basis_kind,
        measurement_kind=kwargs.pop("measurement_kind", ProductionMeasurementKind.VOLUME),
        **kwargs,
    )


def compute_refinery_yield(
    product_output: ProductionObservation,
    crude_intake: ProductionObservation,
) -> Decimal:
    """Compute exact product yield ``output / intake`` in common Core Units."""
    ensure_actual_production(product_output)
    ensure_actual_production(crude_intake)
    if crude_intake.value <= Decimal("0"):
        raise ValueError("crude_intake must be strictly positive")
    if product_output.unit.strip().lower() == crude_intake.unit.strip().lower():
        out_val = product_output.value
    else:
        q = convert_units(Quantity(product_output.value, product_output.unit), crude_intake.unit)
        out_val = q.magnitude if isinstance(q.magnitude, Decimal) else Decimal(str(q.magnitude))
    return out_val / crude_intake.value
