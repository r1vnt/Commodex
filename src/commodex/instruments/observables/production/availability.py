"""Available production / capacity observations and availability-factor calculation (Section 19.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from .types import (
    ProductionBasisKind,
    ProductionCategory,
    ProductionMeasurementKind,
    ProductionObservation,
)

__all__ = (
    "create_available_production",
    "compute_availability_factor",
)


def create_available_production(
    production_id: str,
    *,
    asset_id: str,
    commodity: str,
    value: Decimal | int | str,
    unit: str,
    measurement_kind: ProductionMeasurementKind | str = ProductionMeasurementKind.RATE,
    **kwargs: Any,
) -> ProductionObservation:
    """Create an available operational production/capacity observation (distinct from theoretical capacity)."""
    kwargs.pop("category", None)
    kwargs.pop("basis_kind", None)
    return ProductionObservation(
        production_id=production_id,
        asset_id=asset_id,
        commodity=commodity,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=ProductionCategory.AVAILABILITY,
        basis_kind=ProductionBasisKind.AVAILABLE_CAPACITY,
        measurement_kind=measurement_kind,
        **kwargs,
    )


def compute_availability_factor(
    available: ProductionObservation,
    theoretical_capacity: ProductionObservation,
) -> Decimal:
    """Compute exact availability ratio ``available / theoretical_capacity`` in common Core Units."""
    if not isinstance(available, ProductionObservation) or not isinstance(theoretical_capacity, ProductionObservation):
        raise TypeError("Both arguments must be ProductionObservation instances")
    if available.basis_kind is not ProductionBasisKind.AVAILABLE_CAPACITY:
        raise ValueError("First argument must have basis_kind=AVAILABLE_CAPACITY")
    if not theoretical_capacity.is_theoretical_capacity:
        raise ValueError("Second argument must have basis_kind=THEORETICAL_CAPACITY")
    if theoretical_capacity.value <= Decimal("0"):
        raise ValueError("theoretical_capacity must be strictly positive")

    if available.unit.strip().lower() == theoretical_capacity.unit.strip().lower():
        avail_val = available.value
    else:
        q = convert_units(Quantity(available.value, available.unit), theoretical_capacity.unit)
        avail_val = q.magnitude if isinstance(q.magnitude, Decimal) else Decimal(str(q.magnitude))
    return avail_val / theoretical_capacity.value
