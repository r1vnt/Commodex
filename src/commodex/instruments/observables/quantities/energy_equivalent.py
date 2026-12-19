"""Energy-equivalent physical quantity conversions using explicit calorific values and Core Units (Section 16.2)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from ..enums import ObservationOrigin
from .types import (
    CalorificBasis,
    MeasurementBasis,
    QuantityObservation,
    QuantityReferenceConditions,
)

__all__ = (
    "create_energy_equivalent_quantity",
    "convert_quantity_to_energy_equivalent",
)


def create_energy_equivalent_quantity(
    quantity: Quantity | Decimal | int | str,
    *,
    unit: str | None = None,
    calorific_basis: CalorificBasis | str = CalorificBasis.GCV_HHV,
    reference_conditions: QuantityReferenceConditions | None = None,
    **kwargs: Any,
) -> QuantityObservation:
    """Create an energy-equivalent :class:`QuantityObservation` preserving its :class:`CalorificBasis`."""
    q = quantity if isinstance(quantity, Quantity) else Quantity(quantity, unit or "")
    kwargs.pop("measurement_basis", None)
    cb = CalorificBasis(str(calorific_basis).strip().lower())
    rc = reference_conditions or QuantityReferenceConditions(calorific_basis=cb)
    return QuantityObservation(
        quantity=q,
        measurement_basis=MeasurementBasis.ENERGY_EQUIVALENT,
        reference_conditions=rc,
        **kwargs,
    )


def convert_quantity_to_energy_equivalent(
    observation: QuantityObservation,
    *,
    heating_value: Decimal,
    heating_value_energy_unit: str,
    heating_value_denominator_unit: str,
    target_energy_unit: str | None = None,
    calorific_basis: CalorificBasis | str = CalorificBasis.GCV_HHV,
) -> QuantityObservation:
    """Convert mass or volume ``observation`` to energy equivalent via Core Units and explicit heating value.

    Never assumes a default calorific value (HHV/LHV); caller must supply the explicit heating value
    and its numerator/denominator units (e.g. ``38.5 MJ`` per ``m^3`` -> ``MWh`` or ``MMBtu``).
    """
    if not isinstance(observation, QuantityObservation):
        raise TypeError("observation must be a QuantityObservation")
    if isinstance(heating_value, (bool, float)) or not isinstance(heating_value, Decimal) or heating_value <= 0:
        raise ValueError("heating_value must be a positive Decimal")
    cb = CalorificBasis(str(calorific_basis).strip().lower())
    if cb is CalorificBasis.NOT_APPLICABLE:
        raise ValueError("Energy-equivalent conversion requires GCV_HHV or NCV_LHV calorific_basis")

    # Convert observation quantity into heating_value_denominator_unit via Core Units
    aligned = (
        observation.quantity
        if observation.unit.strip().lower() == heating_value_denominator_unit.strip().lower()
        else convert_units(observation.quantity, heating_value_denominator_unit)
    )
    aligned_val = aligned.magnitude if isinstance(aligned.magnitude, Decimal) else Decimal(str(aligned.magnitude))
    raw_energy = Quantity(aligned_val * heating_value, heating_value_energy_unit)
    final_energy = (
        raw_energy
        if target_energy_unit is None or target_energy_unit.strip().lower() == heating_value_energy_unit.strip().lower()
        else convert_units(raw_energy, target_energy_unit)
    )

    rc = QuantityReferenceConditions(
        temperature=observation.reference_conditions.temperature if observation.reference_conditions else None,
        temperature_unit=observation.reference_conditions.temperature_unit if observation.reference_conditions else None,
        pressure=observation.reference_conditions.pressure if observation.reference_conditions else None,
        pressure_unit=observation.reference_conditions.pressure_unit if observation.reference_conditions else None,
        calorific_basis=cb,
        heating_value=heating_value,
        heating_value_unit=f"{heating_value_energy_unit}/{heating_value_denominator_unit}",
    )
    return QuantityObservation(
        quantity=final_energy,
        quantity_stage=observation.quantity_stage,
        provenance_kind=observation.provenance_kind,
        measurement_basis=MeasurementBasis.ENERGY_EQUIVALENT,
        measurement_method=observation.measurement_method,
        measurement_interval=observation.measurement_interval,
        reference_conditions=rc,
        measurement_uncertainty=observation.measurement_uncertainty,
        source_reference=observation.source_reference,
        observable_id=observation.observable_id,
        commodity=observation.commodity,
        location=observation.location,
        reference_date=observation.reference_date,
        observed_at=observation.observed_at,
        published_at=observation.published_at,
        origin=ObservationOrigin.CALCULATED,
        status=observation.status,
        metadata={
            **dict(observation.metadata),
            "source_quantity_value": str(observation.value),
            "source_quantity_unit": observation.unit,
            "heating_value": str(heating_value),
            "calorific_basis": cb.value,
        },
    )
