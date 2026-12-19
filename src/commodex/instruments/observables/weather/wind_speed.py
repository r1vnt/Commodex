"""Wind speed observations with exact speed conversions and hub-height metadata (Section 24.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .enums import WeatherVariable, WindSpeedUnit
from .types import WeatherObservation, _non_negative_decimal, _positive_decimal

__all__ = (
    "create_wind_speed_observation",
    "convert_wind_speed",
)

# Exact conversion factors to m/s
_TO_MPS: dict[str, Decimal] = {
    "m/s": Decimal("1"),
    "km/h": Decimal("1000") / Decimal("3600"),
    "kt": Decimal("1852") / Decimal("3600"),
    "mph": Decimal("1609.344") / Decimal("3600"),
}


def convert_wind_speed(
    value: Decimal | int | str,
    from_unit: WindSpeedUnit | str,
    to_unit: WindSpeedUnit | str,
) -> Decimal:
    """Convert non-negative wind speed between ``m/s``, ``km/h``, ``kt``, and ``mph``."""
    val = _non_negative_decimal(value, "value")
    src = from_unit.value if isinstance(from_unit, WindSpeedUnit) else WindSpeedUnit(str(from_unit).strip()).value
    dst = to_unit.value if isinstance(to_unit, WindSpeedUnit) else WindSpeedUnit(str(to_unit).strip()).value
    if src == dst:
        return val
    return (val * _TO_MPS[src]) / _TO_MPS[dst]


def create_wind_speed_observation(
    observation_id: str,
    *,
    station_reference: str,
    value: Decimal | int | str,
    unit: WindSpeedUnit | str = WindSpeedUnit.METRES_PER_SECOND,
    measurement_height_m: Decimal | int | str | None = None,
    **kwargs: Any,
) -> WeatherObservation:
    """Create a non-negative wind speed :class:`WeatherObservation` (optional anemometer/hub height)."""
    val = _non_negative_decimal(value, "value")
    w_unit = unit if isinstance(unit, WindSpeedUnit) else WindSpeedUnit(str(unit).strip())
    meta = dict(kwargs.pop("metadata", {}) or {})
    if measurement_height_m is not None:
        meta["measurement_height_m"] = str(_positive_decimal(measurement_height_m, "measurement_height_m"))
    kwargs.pop("variable", None)
    return WeatherObservation(
        observation_id=observation_id,
        station_reference=station_reference,
        variable=WeatherVariable.WIND_SPEED,
        value=val,
        unit=w_unit.value,
        metadata=meta,
        **kwargs,
    )
