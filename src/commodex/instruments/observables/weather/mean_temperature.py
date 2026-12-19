"""Daily mean/reference temperature observations following contractual methodology (Section 24.3)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from ..enums import ObservationOrigin
from .enums import TemperatureMethodology, TemperatureUnit, WeatherVariable
from .temperature import convert_absolute_temperature
from .types import WeatherObservation, _coerce_temp_unit

__all__ = (
    "create_mean_temperature",
    "compute_min_max_mean_temperature",
    "compute_hourly_mean_temperature",
)

_TWO = Decimal("2")
_ZERO = Decimal("0")


def create_mean_temperature(
    observation_id: str,
    *,
    station_reference: str,
    value: Decimal | int | str,
    unit: TemperatureUnit | str = TemperatureUnit.CELSIUS,
    methodology: TemperatureMethodology | str = TemperatureMethodology.MIN_MAX_AVERAGE,
    **kwargs: Any,
) -> WeatherObservation:
    """Create a daily mean/reference temperature :class:`WeatherObservation`."""
    t_unit = _coerce_temp_unit(unit)
    convert_absolute_temperature(value, t_unit, TemperatureUnit.KELVIN)
    meth = (
        methodology
        if isinstance(methodology, TemperatureMethodology)
        else TemperatureMethodology(str(methodology))
    )
    kwargs.pop("variable", None)
    kwargs.setdefault("measurement_method", meth.value)
    return WeatherObservation(
        observation_id=observation_id,
        station_reference=station_reference,
        variable=WeatherVariable.MEAN_TEMPERATURE,
        value=value,  # type: ignore[arg-type]
        unit=t_unit.value,
        **kwargs,
    )


def compute_min_max_mean_temperature(
    min_temp: WeatherObservation,
    max_temp: WeatherObservation,
    *,
    observation_id: str,
    target_unit: TemperatureUnit | str | None = None,
    allow_forecasts: bool = False,
) -> WeatherObservation:
    """Compute standard CME/weather-derivative daily reference temperature ``(T_min + T_max) / 2``."""
    if not isinstance(min_temp, WeatherObservation) or not isinstance(max_temp, WeatherObservation):
        raise TypeError("min_temp and max_temp must be WeatherObservation instances")
    if min_temp.station_reference != max_temp.station_reference:
        raise ValueError(
            f"Station mismatch: {min_temp.station_reference!r} vs {max_temp.station_reference!r}"
        )
    if not allow_forecasts and (min_temp.is_forecast or max_temp.is_forecast):
        raise ValueError("Cannot mix forecast observations in daily mean temperature without allow_forecasts=True")

    unit = _coerce_temp_unit(target_unit if target_unit is not None else min_temp.unit)
    t_min = convert_absolute_temperature(min_temp.value, min_temp.unit, unit)
    t_max = convert_absolute_temperature(max_temp.value, max_temp.unit, unit)
    if t_min > t_max:
        raise ValueError(f"Minimum temperature ({t_min} {unit.value}) exceeds maximum ({t_max} {unit.value})")

    mean_val = (t_min + t_max) / _TWO
    obs_date = min_temp.observation_date or max_temp.observation_date
    return WeatherObservation(
        observation_id=observation_id,
        station_reference=min_temp.station_reference,
        variable=WeatherVariable.MEAN_TEMPERATURE,
        value=mean_val,
        unit=unit.value,
        observation_date=obs_date,
        measurement_method=TemperatureMethodology.MIN_MAX_AVERAGE.value,
        is_forecast=(min_temp.is_forecast or max_temp.is_forecast),
        origin=ObservationOrigin.CALCULATED,
        metadata={"min_observation_id": min_temp.observation_id, "max_observation_id": max_temp.observation_id},
    )


def compute_hourly_mean_temperature(
    observations: Sequence[WeatherObservation],
    *,
    observation_id: str,
    observation_date: date,
    target_unit: TemperatureUnit | str | None = None,
    allow_forecasts: bool = False,
) -> WeatherObservation:
    """Compute arithmetic mean daily temperature from hourly realised observations."""
    if not observations:
        raise ValueError("observations cannot be empty")
    if not allow_forecasts and any(o.is_forecast for o in observations):
        raise ValueError("Cannot mix forecast observations in hourly mean temperature without allow_forecasts=True")
    station = observations[0].station_reference
    unit = _coerce_temp_unit(target_unit if target_unit is not None else observations[0].unit)
    total = sum((convert_absolute_temperature(o.value, o.unit, unit) for o in observations), _ZERO)
    mean_val = total / Decimal(len(observations))
    return WeatherObservation(
        observation_id=observation_id,
        station_reference=station,
        variable=WeatherVariable.MEAN_TEMPERATURE,
        value=mean_val,
        unit=unit.value,
        observation_date=observation_date,
        measurement_method=TemperatureMethodology.HOURLY_ARITHMETIC_MEAN.value,
        is_forecast=any(o.is_forecast for o in observations),
        origin=ObservationOrigin.CALCULATED,
        metadata={"sample_count": len(observations)},
    )
