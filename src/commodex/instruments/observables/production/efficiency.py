"""Production conversion and thermal efficiency observations (Section 19.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from .base import ensure_actual_production
from .types import EfficiencyObservation, ProductionObservation

__all__ = (
    "EfficiencyObservation",
    "create_efficiency_observation",
    "compute_conversion_efficiency",
)


def create_efficiency_observation(
    efficiency_id: str,
    *,
    asset_id: str,
    efficiency_ratio: Decimal | int | str,
    **kwargs: Any,
) -> EfficiencyObservation:
    """Create an immutable :class:`EfficiencyObservation`."""
    return EfficiencyObservation(
        efficiency_id=efficiency_id,
        asset_id=asset_id,
        efficiency_ratio=efficiency_ratio,  # type: ignore[arg-type]
        **kwargs,
    )


def compute_conversion_efficiency(
    output_obs: ProductionObservation,
    input_obs: ProductionObservation,
    *,
    efficiency_id: str,
    basis: str = "thermal_efficiency",
) -> EfficiencyObservation:
    """Compute conversion efficiency ``output / input`` aligned in Core Units."""
    ensure_actual_production(output_obs)
    ensure_actual_production(input_obs)
    if input_obs.value <= Decimal("0"):
        raise ValueError("input_obs value must be strictly positive")
    if output_obs.unit.strip().lower() == input_obs.unit.strip().lower():
        out_val = output_obs.value
    else:
        q = convert_units(Quantity(output_obs.value, output_obs.unit), input_obs.unit)
        out_val = q.magnitude if isinstance(q.magnitude, Decimal) else Decimal(str(q.magnitude))
    return EfficiencyObservation(
        efficiency_id=efficiency_id,
        asset_id=output_obs.asset_id,
        efficiency_ratio=out_val / input_obs.value,
        reference_date=output_obs.reference_date or input_obs.reference_date,
        interval=output_obs.interval or input_obs.interval,
        basis=basis,
        metadata={
            "output_production_id": output_obs.production_id,
            "input_production_id": input_obs.production_id,
        },
    )
