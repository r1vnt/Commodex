"""Derived emissions intensity observable (emissions / physical output) (Section 33.1)."""

from __future__ import annotations

from decimal import Decimal

from .types import (
    DerivationProvenance,
    DerivedInputValue,
    DerivedObservableKind,
    DerivedObservation,
)

__all__ = (
    "derive_emissions_intensity",
)

_ZERO = Decimal("0")


def derive_emissions_intensity(
    emissions: DerivedInputValue,
    physical_output: DerivedInputValue,
    *,
    derived_id: str,
    observation_id: str,
    ghg_type: str,
    measurement_scope: str,
    methodology_reference: str,
    gwp_basis: str | None = None,
) -> DerivedObservation:
    """Derive emissions intensity ``emissions / physical_output`` preserving environmental context."""
    if emissions.value < _ZERO:
        raise ValueError(f"emissions cannot be negative (got {emissions.value})")
    if physical_output.value <= _ZERO:
        raise ValueError(f"physical_output must be strictly positive (got {physical_output.value})")

    val = emissions.value / physical_output.value
    unit_label = f"{emissions.unit}/{physical_output.unit}"
    prov = DerivationProvenance(
        derived_id=derived_id,
        kind=DerivedObservableKind.EMISSIONS_INTENSITY,
        inputs_used={"emissions": emissions, "physical_output": physical_output},
        parameters_used={
            "ghg_type": ghg_type,
            "measurement_scope": measurement_scope,
            "methodology_reference": methodology_reference,
            "gwp_basis": gwp_basis,
        },
        expression_or_formula="emissions / physical_output",
        dependency_order=(emissions.observable_id, physical_output.observable_id, derived_id),
    )
    return DerivedObservation(
        observation_id=observation_id,
        derived_id=derived_id,
        value=val,
        unit=unit_label,
        as_of_date=emissions.observation_date or physical_output.observation_date,
        timestamp=emissions.timestamp or physical_output.timestamp,
        provenance=prov,
    )
