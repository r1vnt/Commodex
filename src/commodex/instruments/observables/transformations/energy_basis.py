"""Energy-basis transformations (gas volume or fuel mass to energy using explicit calorific value) (Section 32.1)."""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum

from ....core.units.conversions import convert as core_convert_units
from ....core.units.types import Quantity
from ..enums import ObservationOrigin
from .base import BaseTransformation
from .types import (
    TransformableObservation,
    TransformationKind,
    TransformationProvenance,
    _positive_decimal,
)

__all__ = (
    "HeatingValueBasis",
    "VolumeToEnergyTransformation",
    "convert_volume_to_energy",
)


class HeatingValueBasis(StrEnum):
    """Explicit calorific heating-value basis (Gross/HHV vs Net/LHV)."""

    HHV = "hhv"  # Higher / Gross Calorific Value (GCV)
    LHV = "lhv"  # Lower / Net Calorific Value (NCV)


def convert_volume_to_energy(
    obs: TransformableObservation,
    *,
    calorific_value: Decimal | int | str,
    energy_unit_of_cv: str,
    physical_unit_of_cv: str | None = None,
    target_energy_unit: str | None = None,
    heating_value_basis: HeatingValueBasis | str = HeatingValueBasis.HHV,
    reference_conditions: str | None = None,
    output_id: str | None = None,
) -> TransformableObservation:
    """Convert physical gas volume or fuel mass to energy using an externally supplied calorific value.

    Never hardcodes universal calorific values. Uses Core Units to align both physical
    input units and final target energy units.
    """
    if not isinstance(obs, TransformableObservation):
        raise TypeError("obs must be a TransformableObservation")
    cv = _positive_decimal(calorific_value, "calorific_value")
    hv_basis = (
        heating_value_basis
        if isinstance(heating_value_basis, HeatingValueBasis)
        else HeatingValueBasis(str(heating_value_basis).strip().lower())
    )

    phys_unit = physical_unit_of_cv or obs.unit
    if obs.unit.strip().lower() != phys_unit.strip().lower():
        q_in = core_convert_units(Quantity(obs.value, obs.unit), phys_unit)
        aligned_phys = q_in.magnitude if isinstance(q_in.magnitude, Decimal) else Decimal(str(q_in.magnitude))
    else:
        aligned_phys = obs.value

    raw_energy = aligned_phys * cv
    final_energy_unit = target_energy_unit or energy_unit_of_cv
    if final_energy_unit.strip().lower() != energy_unit_of_cv.strip().lower():
        q_out = core_convert_units(Quantity(raw_energy, energy_unit_of_cv), final_energy_unit)
        final_energy = q_out.magnitude if isinstance(q_out.magnitude, Decimal) else Decimal(str(q_out.magnitude))
    else:
        final_energy = raw_energy

    prov = TransformationProvenance(
        transformation_kind=TransformationKind.ENERGY_BASIS,
        source_observation_ids=(obs.observation_id,),
        source_observations=(obs,),
        assumptions={
            "calorific_value": str(cv),
            "calorific_unit": f"{energy_unit_of_cv}/{phys_unit}",
            "heating_value_basis": hv_basis.value,
            "reference_conditions": reference_conditions,
            "target_energy_unit": final_energy_unit,
        },
        core_engine_used="core.units.conversions.convert",
        prior_steps=(obs.provenance,) if obs.provenance is not None else (),
    )
    return TransformableObservation(
        observation_id=output_id or f"{obs.observation_id}__energy_{final_energy_unit}",
        value=final_energy,
        unit=final_energy_unit,
        currency=None,
        timestamp=obs.timestamp,
        observation_date=obs.observation_date,
        interval=obs.interval,
        is_rate=obs.is_rate,
        is_additive=obs.is_additive,
        origin=ObservationOrigin.CALCULATED,
        status=obs.status,
        provenance=prov,
    )


class VolumeToEnergyTransformation(BaseTransformation):
    """Composable unary physical-to-energy transformation."""

    def __init__(
        self,
        *,
        calorific_value: Decimal | int | str,
        energy_unit_of_cv: str,
        physical_unit_of_cv: str | None = None,
        target_energy_unit: str | None = None,
        heating_value_basis: HeatingValueBasis | str = HeatingValueBasis.HHV,
        reference_conditions: str | None = None,
        name: str | None = None,
    ) -> None:
        self._cv = _positive_decimal(calorific_value, "calorific_value")
        self._e_unit = energy_unit_of_cv
        self._p_unit = physical_unit_of_cv
        self._target = target_energy_unit
        self._basis = heating_value_basis
        self._ref_cond = reference_conditions
        self._name = name or f"energy_basis:{target_energy_unit or energy_unit_of_cv}"

    @property
    def name(self) -> str:
        return self._name

    @property
    def kind(self) -> TransformationKind:
        return TransformationKind.ENERGY_BASIS

    def apply(self, obs: TransformableObservation, *, output_id: str | None = None) -> TransformableObservation:
        return convert_volume_to_energy(
            obs,
            calorific_value=self._cv,
            energy_unit_of_cv=self._e_unit,
            physical_unit_of_cv=self._p_unit,
            target_energy_unit=self._target,
            heating_value_basis=self._basis,
            reference_conditions=self._ref_cond,
            output_id=output_id,
        )
