"""Daily/interval maximum temperature observations (Section 24.1)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from ..enums import ObservationOrigin
from .enums import TemperatureUnit, WeatherVariable
from .temperature import convert_absolute_temperature
from .types import WeatherObservation, _coerce_temp_unit

__all__ = (
    "create_maximum_temperature",
    "compute_daily_maximum_temperature",
)


def create_maximum_temperature(
    observation_id: str,
    *,
    station_reference: str,
    value: Decimal | int | str,
    unit: TemperatureUnit | str = TemperatureUnit.CELSIUS,
    **kwargs: Any,
) -> WeatherObservation:
    """Create a maximum-temperature :class:`WeatherObservation`."""
    t_unit = _coerce_temp_unit(unit)
    convert_absolute_temperature(value, t_unit, TemperatureUnit.KELVIN)
    kwargs.pop("variable", None)
    return WeatherObservation(
        observation_id=observation_id,
        station_reference=station_reference,
        variable=WeatherVariable.MAXIMUM_TEMPERATURE,
        value=value,  # type: ignore[arg-type]
        unit=t_unit.value,
        **kwargs,
    )


def compute_daily_maximum_temperature(
    observations: Sequence[WeatherObservation],
    *,
    observation_id: str,
    observation_date: date,
    target_unit: TemperatureUnit | str | None = None,
    allow_forecasts: bool = False,
) -> WeatherObservation:
    """Derive daily maximum temperature from intradaily realised temperature observations."""
    if not observations:
        raise ValueError("observations cannot be empty")
    if not allow_forecasts and any(o.is_forecast for o in observations):
        raise ValueError("Cannot mix forecast observations in daily maximum temperature without allow_forecasts=True")
    station = observations[0].station_reference
    unit = _coerce_temp_unit(target_unit if target_unit is not None else observations[0].unit)
    values = [convert_absolute_temperature(o.value, o.unit, unit) for o in observations]
    return WeatherObservation(
        observation_id=observation_id,
        station_reference=station,
        variable=WeatherVariable.MAXIMUM_TEMPERATURE,
        value=max(values),
        unit=unit.value,
        observation_date=observation_date,
        is_forecast=any(o.is_forecast for o in observations),
        origin=ObservationOrigin.CALCULATED,
        metadata={"sample_count": len(observations)},
    )
