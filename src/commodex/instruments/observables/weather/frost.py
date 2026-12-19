"""Frost event observations and frost-day counting for agricultural weather contracts (Section 24.1)."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from .enums import TemperatureUnit, WeatherVariable
from .temperature import convert_absolute_temperature
from .types import WeatherObservation, _coerce_temp_unit, _exact_decimal, _non_negative_decimal

__all__ = (
    "create_frost_observation",
    "is_frost_day",
    "count_frost_days",
)


def create_frost_observation(
    observation_id: str,
    *,
    station_reference: str,
    frost_hours: Decimal | int | str,
    threshold_temperature: Decimal | int | str = Decimal("0"),
    threshold_unit: TemperatureUnit | str = TemperatureUnit.CELSIUS,
    **kwargs: Any,
) -> WeatherObservation:
    """Create a frost duration (hours) :class:`WeatherObservation` with explicit threshold temperature."""
    hrs = _non_negative_decimal(frost_hours, "frost_hours")
    t_unit = _coerce_temp_unit(threshold_unit)
    thresh = _exact_decimal(threshold_temperature, "threshold_temperature")
    meta = dict(kwargs.pop("metadata", {}) or {})
    meta["threshold_temperature"] = str(thresh)
    meta["threshold_unit"] = t_unit.value
    kwargs.pop("variable", None)
    return WeatherObservation(
        observation_id=observation_id,
        station_reference=station_reference,
        variable=WeatherVariable.FROST,
        value=hrs,
        unit="h",
        metadata=meta,
        **kwargs,
    )


def is_frost_day(
    min_temp_obs: WeatherObservation,
    *,
    frost_threshold: Decimal | int | str,
    threshold_unit: TemperatureUnit | str = TemperatureUnit.CELSIUS,
    allow_forecasts: bool = False,
) -> bool:
    """Return True if daily minimum temperature is at or below contractual ``frost_threshold``."""
    if not isinstance(min_temp_obs, WeatherObservation):
        raise TypeError("min_temp_obs must be a WeatherObservation")
    if not allow_forecasts and min_temp_obs.is_forecast:
        raise ValueError("Cannot use forecast observation for frost-day settlement without allow_forecasts=True")
    t_unit = _coerce_temp_unit(threshold_unit)
    thresh = _exact_decimal(frost_threshold, "frost_threshold")
    obs_temp = convert_absolute_temperature(min_temp_obs.value, min_temp_obs.unit, t_unit)
    return obs_temp <= thresh


def count_frost_days(
    daily_min_observations: Sequence[WeatherObservation],
    *,
    frost_threshold: Decimal | int | str,
    threshold_unit: TemperatureUnit | str = TemperatureUnit.CELSIUS,
    allow_forecasts: bool = False,
) -> int:
    """Count frost days across realised daily minimum temperature observations."""
    return sum(
        1
        for obs in daily_min_observations
        if is_frost_day(
            obs,
            frost_threshold=frost_threshold,
            threshold_unit=threshold_unit,
            allow_forecasts=allow_forecasts,
        )
    )
