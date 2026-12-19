"""Standard reference temperature & pressure conversions using Core Units (Section 16.2)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from ..enums import ObservationOrigin
from .types import MeasurementBasis, QuantityObservation, QuantityReferenceConditions

__all__ = (
    "create_standard_conditions_quantity",
    "convert_volume_to_standard_conditions",
)

_KELVIN_OFFSET = Decimal("273.15")
_ONE = Decimal("1")


def _to_kelvin(temp: Decimal, unit: str) -> Decimal:
    u = unit.strip().lower()
    if u in {"k", "kelvin"}:
        val = temp
    elif u in {"c", "degc", "celsius"}:
        val = temp + _KELVIN_OFFSET
    elif u in {"f", "degf", "fahrenheit"}:
        val = (temp - Decimal("32")) * Decimal("5") / Decimal("9") + _KELVIN_OFFSET
    else:
        val = Decimal(str(convert_units(Quantity(temp, unit), "K").magnitude))
    if val <= Decimal("0"):
        raise ValueError(f"Absolute temperature must be positive in Kelvin (got {val} K)")
    return val


def _to_kpa(pressure: Decimal, unit: str) -> Decimal:
    if unit.strip().lower() == "kpa":
        return pressure
    return Decimal(str(convert_units(Quantity(pressure, unit), "kPa").magnitude))


def create_standard_conditions_quantity(
    quantity: Quantity | Decimal | int | str,
    *,
    reference_conditions: QuantityReferenceConditions,
    unit: str | None = None,
    **kwargs: Any,
) -> QuantityObservation:
    """Create a standard-conditions :class:`QuantityObservation` requiring explicit temperature/pressure metadata."""
    if not isinstance(reference_conditions, QuantityReferenceConditions):
        raise TypeError("reference_conditions must be a QuantityReferenceConditions instance")
    if reference_conditions.temperature is None or reference_conditions.pressure is None:
        raise ValueError("Standard-conditions quantity requires explicit reference temperature and pressure")
    q = quantity if isinstance(quantity, Quantity) else Quantity(quantity, unit or "")
    kwargs.pop("measurement_basis", None)
    return QuantityObservation(
        quantity=q,
        measurement_basis=MeasurementBasis.STANDARD_CONDITIONS,
        reference_conditions=reference_conditions,
        **kwargs,
    )


def convert_volume_to_standard_conditions(
    actual_obs: QuantityObservation,
    *,
    standard_conditions: QuantityReferenceConditions,
    target_unit: str | None = None,
) -> QuantityObservation:
    """Convert actual metered gas volume to standard conditions via ``V_std = V_act * (P_act/P_std) * (T_std/T_act) * (Z_std/Z_act)``.

    Requires explicit absolute temperature and pressure on both actual and standard conditions;
    never guesses compressibility or standard state silently.
    """
    if not isinstance(actual_obs, QuantityObservation):
        raise TypeError("actual_obs must be a QuantityObservation")
    if actual_obs.reference_conditions is None:
        raise ValueError("actual_obs must carry actual reference_conditions (temperature and pressure)")
    act = actual_obs.reference_conditions
    if act.temperature is None or act.pressure is None or act.temperature_unit is None or act.pressure_unit is None:
        raise ValueError("actual_obs.reference_conditions requires temperature and absolute pressure")
    if (
        standard_conditions.temperature is None
        or standard_conditions.pressure is None
        or standard_conditions.temperature_unit is None
        or standard_conditions.pressure_unit is None
    ):
        raise ValueError("standard_conditions requires temperature and absolute pressure")

    t_act = _to_kelvin(act.temperature, act.temperature_unit)
    t_std = _to_kelvin(standard_conditions.temperature, standard_conditions.temperature_unit)
    p_act = _to_kpa(act.pressure, act.pressure_unit)
    p_std = _to_kpa(standard_conditions.pressure, standard_conditions.pressure_unit)

    z_act = act.compressibility_factor if act.compressibility_factor is not None else _ONE
    z_std = standard_conditions.compressibility_factor if standard_conditions.compressibility_factor is not None else _ONE

    base_qty = actual_obs.quantity if target_unit is None else convert_units(actual_obs.quantity, target_unit)
    base_val = base_qty.magnitude if isinstance(base_qty.magnitude, Decimal) else Decimal(str(base_qty.magnitude))
    base_unit = f"{base_qty.units:~}" or str(base_qty.units)
    std_vol = base_val * (p_act / p_std) * (t_std / t_act) * (z_std / z_act)

    return QuantityObservation(
        quantity=Quantity(std_vol, base_unit),
        quantity_stage=actual_obs.quantity_stage,
        provenance_kind=actual_obs.provenance_kind,
        measurement_basis=MeasurementBasis.STANDARD_CONDITIONS,
        measurement_method=actual_obs.measurement_method,
        measurement_interval=actual_obs.measurement_interval,
        reference_conditions=standard_conditions,
        measurement_uncertainty=actual_obs.measurement_uncertainty,
        source_reference=actual_obs.source_reference,
        observable_id=actual_obs.observable_id,
        commodity=actual_obs.commodity,
        location=actual_obs.location,
        reference_date=actual_obs.reference_date,
        observed_at=actual_obs.observed_at,
        published_at=actual_obs.published_at,
        origin=ObservationOrigin.CALCULATED,
        status=actual_obs.status,
        metadata={
            **dict(actual_obs.metadata),
            "actual_volume": str(actual_obs.value),
            "actual_temperature_K": str(t_act),
            "standard_temperature_K": str(t_std),
            "actual_pressure_kPa": str(p_act),
            "standard_pressure_kPa": str(p_std),
        },
    )
