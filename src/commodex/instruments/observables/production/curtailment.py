"""Curtailment observations and deemed-generation calculation for renewable PPAs (Section 19.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from ..enums import ObservationOrigin
from .base import ensure_actual_production
from .types import (
    CurtailmentReason,
    ProductionBasisKind,
    ProductionCategory,
    ProductionMeasurementKind,
    ProductionObservation,
)

__all__ = (
    "create_curtailment_observation",
    "compute_deemed_generation",
)


def create_curtailment_observation(
    production_id: str,
    *,
    asset_id: str,
    commodity: str = "electricity",
    value: Decimal | int | str,
    unit: str = "MWh",
    reason: CurtailmentReason | str = CurtailmentReason.GRID_CONGESTION,
    measurement_kind: ProductionMeasurementKind | str = ProductionMeasurementKind.VOLUME,
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> ProductionObservation:
    """Create a curtailed production/generation observation."""
    kwargs.pop("category", None)
    kwargs.pop("basis_kind", None)
    cr = CurtailmentReason(str(reason).strip().lower())
    merged = dict(metadata or {})
    merged["curtailment_reason"] = cr.value
    return ProductionObservation(
        production_id=production_id,
        asset_id=asset_id,
        commodity=commodity,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=ProductionCategory.CURTAILMENT,
        basis_kind=ProductionBasisKind.CURTAILED,
        measurement_kind=measurement_kind,
        metadata=merged,
        **kwargs,
    )


def compute_deemed_generation(
    actual_generation: ProductionObservation,
    curtailment: ProductionObservation,
    *,
    production_id: str,
) -> ProductionObservation:
    """Compute deemed generation ``actual + curtailed`` in Core Units (marked ``basis_kind=DEEMED``)."""
    ensure_actual_production(actual_generation)
    if not isinstance(curtailment, ProductionObservation) or curtailment.basis_kind is not ProductionBasisKind.CURTAILED:
        raise ValueError("curtailment must be a ProductionObservation with basis_kind=CURTAILED")
    if actual_generation.asset_id != curtailment.asset_id:
        raise ValueError("actual_generation and curtailment must reference the same asset_id")

    if curtailment.unit.strip().lower() == actual_generation.unit.strip().lower():
        curt_val = curtailment.value
    else:
        q = convert_units(Quantity(curtailment.value, curtailment.unit), actual_generation.unit)
        curt_val = q.magnitude if isinstance(q.magnitude, Decimal) else Decimal(str(q.magnitude))

    return ProductionObservation(
        production_id=production_id,
        asset_id=actual_generation.asset_id,
        commodity=actual_generation.commodity,
        value=actual_generation.value + curt_val,
        unit=actual_generation.unit,
        category=ProductionCategory.GENERATION,
        basis_kind=ProductionBasisKind.DEEMED,
        measurement_kind=actual_generation.measurement_kind,
        interval=actual_generation.interval,
        reference_date=actual_generation.reference_date,
        origin=ObservationOrigin.CALCULATED,
        metadata={
            "actual_value": str(actual_generation.value),
            "curtailed_value": str(curt_val),
        },
    )
