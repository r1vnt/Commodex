"""Atmospheric pressure observations and unit conversion (Section 24.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .enums import PressureUnit, WeatherVariable
from .types import WeatherObservation, _positive_decimal

__all__ = (
    "create_atmospheric_pressure_observation",
    "convert_atmospheric_pressure",
)

# Exact factors to Pascals
_TO_PA: dict[str, Decimal] = {
    "Pa": Decimal("1"),
    "hPa": Decimal("100"),
    "mbar": Decimal("100"),
    "kPa": Decimal("1000"),
    "inHg": Decimal("3386.389"),
}


def convert_atmospheric_pressure(
    value: Decimal | int | str,
    from_unit: PressureUnit | str,
    to_unit: PressureUnit | str,
) -> Decimal:
    """Convert positive atmospheric pressure between ``hPa``, ``mbar``, ``Pa``, ``kPa``, and ``inHg``."""
    val = _positive_decimal(value, "value")
    src = from_unit.value if isinstance(from_unit, PressureUnit) else PressureUnit(str(from_unit).strip()).value
    dst = to_unit.value if isinstance(to_unit, PressureUnit) else PressureUnit(str(to_unit).strip()).value
    if src == dst:
        return val
    return (val * _TO_PA[src]) / _TO_PA[dst]


def create_atmospheric_pressure_observation(
    observation_id: str,
    *,
    station_reference: str,
    value: Decimal | int | str,
    unit: PressureUnit | str = PressureUnit.HECTOPASCAL,
    is_sea_level_adjusted: bool = True,
    **kwargs: Any,
) -> WeatherObservation:
    """Create a strictly positive atmospheric pressure :class:`WeatherObservation`."""
    val = _positive_decimal(value, "value")
    p_unit = unit if isinstance(unit, PressureUnit) else PressureUnit(str(unit).strip())
    if not isinstance(is_sea_level_adjusted, bool):
        raise TypeError("is_sea_level_adjusted must be a bool")
    meta = dict(kwargs.pop("metadata", {}) or {})
    meta["is_sea_level_adjusted"] = is_sea_level_adjusted
    kwargs.pop("variable", None)
    return WeatherObservation(
        observation_id=observation_id,
        station_reference=station_reference,
        variable=WeatherVariable.ATMOSPHERIC_PRESSURE,
        value=val,
        unit=p_unit.value,
        metadata=meta,
        **kwargs,
    )
