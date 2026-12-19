"""Temperature observations and strict affine vs difference temperature conversions (Section 24.3).

Absolute temperatures use affine conversions (with +32 / +273.15 offsets).
Temperature differences and degree-days use pure linear scaling (9/5 or 5/9) WITHOUT offset.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .enums import TemperatureUnit, WeatherVariable
from .types import WeatherObservation, _coerce_temp_unit, _exact_decimal

__all__ = (
    "convert_absolute_temperature",
    "convert_temperature_difference",
    "create_temperature_observation",
)

_NINE = Decimal("9")
_FIVE = Decimal("5")
_THIRTY_TWO = Decimal("32")
_KELVIN_OFFSET = Decimal("273.15")
_ABSOLUTE_ZERO_C = Decimal("-273.15")


def convert_absolute_temperature(
    value: Decimal | int | str,
    from_unit: TemperatureUnit | str,
    to_unit: TemperatureUnit | str,
) -> Decimal:
    """Convert an **absolute** temperature between Celsius, Fahrenheit, and Kelvin (affine)."""
    val = _exact_decimal(value, "value")
    src = _coerce_temp_unit(from_unit)
    dst = _coerce_temp_unit(to_unit)

    if src is TemperatureUnit.CELSIUS:
        celsius = val
    elif src is TemperatureUnit.FAHRENHEIT:
        celsius = (val - _THIRTY_TWO) * _FIVE / _NINE
    else:
        celsius = val - _KELVIN_OFFSET

    if celsius < _ABSOLUTE_ZERO_C:
        raise ValueError(f"Absolute temperature {val} {src.value} is below absolute zero")

    if src is dst:
        return val
    if dst is TemperatureUnit.CELSIUS:
        return celsius
    if dst is TemperatureUnit.FAHRENHEIT:
        return celsius * _NINE / _FIVE + _THIRTY_TWO
    return celsius + _KELVIN_OFFSET


def convert_temperature_difference(
    delta: Decimal | int | str,
    from_unit: TemperatureUnit | str,
    to_unit: TemperatureUnit | str,
) -> Decimal:
    """Convert a **temperature difference / degree-day** value using linear scale factor ONLY (no +32 offset)."""
    val = _exact_decimal(delta, "delta")
    src = _coerce_temp_unit(from_unit)
    dst = _coerce_temp_unit(to_unit)
    if src is dst:
        return val

    # Convert to delta-Celsius/Kelvin first
    if src is TemperatureUnit.FAHRENHEIT:
        delta_c = val * _FIVE / _NINE
    else:
        delta_c = val

    if dst is TemperatureUnit.FAHRENHEIT:
        return delta_c * _NINE / _FIVE
    return delta_c


def create_temperature_observation(
    observation_id: str,
    *,
    station_reference: str,
    value: Decimal | int | str,
    unit: TemperatureUnit | str = TemperatureUnit.CELSIUS,
    **kwargs: Any,
) -> WeatherObservation:
    """Create a temperature :class:`WeatherObservation` validated against absolute zero."""
    t_unit = _coerce_temp_unit(unit)
    # Validate physical lower bound (absolute zero)
    convert_absolute_temperature(value, t_unit, TemperatureUnit.KELVIN)
    kwargs.pop("variable", None)
    return WeatherObservation(
        observation_id=observation_id,
        station_reference=station_reference,
        variable=WeatherVariable.TEMPERATURE,
        value=value,  # type: ignore[arg-type]
        unit=t_unit.value,
        **kwargs,
    )
