"""Derived production/conversion efficiency observable (output / input) (Section 33.1)."""

from __future__ import annotations

from decimal import Decimal

from ....core.units.conversions import convert as core_convert_units
from ....core.units.types import Quantity
from .types import (
    DerivationProvenance,
    DerivedInputValue,
    DerivedObservableKind,
    DerivedObservation,
)

__all__ = (
    "derive_production_efficiency",
)

_ZERO = Decimal("0")


def derive_production_efficiency(
    output_qty: DerivedInputValue,
    input_qty: DerivedInputValue,
    *,
    derived_id: str,
    observation_id: str,
    align_energy_units: bool = True,
) -> DerivedObservation:
    """Derive production efficiency ``output_qty / input_qty`` preserving full input lineage."""
    if input_qty.value <= _ZERO:
        raise ValueError(f"input_qty must be strictly positive (got {input_qty.value})")
    if output_qty.value < _ZERO:
        raise ValueError(f"output_qty cannot be negative (got {output_qty.value})")

    if align_energy_units and output_qty.unit.strip().lower() != input_qty.unit.strip().lower():
        q = core_convert_units(Quantity(output_qty.value, output_qty.unit), input_qty.unit)
        out_aligned = q.magnitude if isinstance(q.magnitude, Decimal) else Decimal(str(q.magnitude))
        out_unit = "ratio"
    elif output_qty.unit.strip().lower() == input_qty.unit.strip().lower():
        out_aligned = output_qty.value
        out_unit = "ratio"
    else:
        out_aligned = output_qty.value
        out_unit = f"{output_qty.unit}/{input_qty.unit}"

    eff = out_aligned / input_qty.value
    prov = DerivationProvenance(
        derived_id=derived_id,
        kind=DerivedObservableKind.PRODUCTION_EFFICIENCY,
        inputs_used={"output": output_qty, "input": input_qty},
        parameters_used={"align_energy_units": align_energy_units},
        expression_or_formula="output / input",
        dependency_order=(output_qty.observable_id, input_qty.observable_id, derived_id),
    )
    return DerivedObservation(
        observation_id=observation_id,
        derived_id=derived_id,
        value=eff,
        unit=out_unit,
        as_of_date=output_qty.observation_date or input_qty.observation_date,
        timestamp=output_qty.timestamp or input_qty.timestamp,
        provenance=prov,
    )
