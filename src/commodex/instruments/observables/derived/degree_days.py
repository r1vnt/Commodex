"""Derived HDD / CDD weather index observables wrapping observables/weather (Section 33.1)."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from ..weather.enums import TemperatureUnit
from ..weather.temperature import convert_absolute_temperature
from .types import (
    DerivationProvenance,
    DerivedInputValue,
    DerivedObservableKind,
    DerivedObservation,
    _exact_decimal,
)

__all__ = (
    "derive_hdd_index",
    "derive_cdd_index",
)

_ZERO = Decimal("0")


def derive_hdd_index(
    daily_temperatures: Sequence[DerivedInputValue],
    *,
    derived_id: str,
    observation_id: str,
    base_temperature: Decimal | int | str,
    base_unit: TemperatureUnit | str = TemperatureUnit.CELSIUS,
    methodology_reference: str,
) -> DerivedObservation:
    """Derive cumulative Heating Degree Days ``sum(max(T_base - T_t, 0))`` with full input provenance."""
    seq = tuple(daily_temperatures)
    if not seq:
        raise ValueError("daily_temperatures cannot be empty")
    t_base = _exact_decimal(base_temperature, "base_temperature")
    unit_enum = base_unit if isinstance(base_unit, TemperatureUnit) else TemperatureUnit(str(base_unit).strip().upper())

    total_hdd = _ZERO
    for o in seq:
        t_aligned = convert_absolute_temperature(o.value, o.unit, unit_enum)
        total_hdd += max(t_base - t_aligned, _ZERO)

    inputs_map = {f"day_{i+1}": o for i, o in enumerate(seq)}
    prov = DerivationProvenance(
        derived_id=derived_id,
        kind=DerivedObservableKind.DEGREE_DAYS,
        inputs_used=inputs_map,
        parameters_used={
            "degree_day_type": "HDD",
            "base_temperature": str(t_base),
            "base_unit": unit_enum.value,
            "methodology_reference": methodology_reference,
        },
        expression_or_formula="sum(max(T_base - T_t, 0))",
        dependency_order=tuple(o.observable_id for o in seq) + (derived_id,),
    )
    return DerivedObservation(
        observation_id=observation_id,
        derived_id=derived_id,
        value=total_hdd,
        unit=f"HDD({unit_enum.value})",
        as_of_date=seq[-1].observation_date,
        provenance=prov,
    )


def derive_cdd_index(
    daily_temperatures: Sequence[DerivedInputValue],
    *,
    derived_id: str,
    observation_id: str,
    base_temperature: Decimal | int | str,
    base_unit: TemperatureUnit | str = TemperatureUnit.CELSIUS,
    methodology_reference: str,
) -> DerivedObservation:
    """Derive cumulative Cooling Degree Days ``sum(max(T_t - T_base, 0))`` with full input provenance."""
    seq = tuple(daily_temperatures)
    if not seq:
        raise ValueError("daily_temperatures cannot be empty")
    t_base = _exact_decimal(base_temperature, "base_temperature")
    unit_enum = base_unit if isinstance(base_unit, TemperatureUnit) else TemperatureUnit(str(base_unit).strip().upper())

    total_cdd = _ZERO
    for o in seq:
        t_aligned = convert_absolute_temperature(o.value, o.unit, unit_enum)
        total_cdd += max(t_aligned - t_base, _ZERO)

    inputs_map = {f"day_{i+1}": o for i, o in enumerate(seq)}
    prov = DerivationProvenance(
        derived_id=derived_id,
        kind=DerivedObservableKind.DEGREE_DAYS,
        inputs_used=inputs_map,
        parameters_used={
            "degree_day_type": "CDD",
            "base_temperature": str(t_base),
            "base_unit": unit_enum.value,
            "methodology_reference": methodology_reference,
        },
        expression_or_formula="sum(max(T_t - T_base, 0))",
        dependency_order=tuple(o.observable_id for o in seq) + (derived_id,),
    )
    return DerivedObservation(
        observation_id=observation_id,
        derived_id=derived_id,
        value=total_cdd,
        unit=f"CDD({unit_enum.value})",
        as_of_date=seq[-1].observation_date,
        provenance=prov,
    )
