"""Cooling Degree Days (CDD) calculations and scale-safe unit conversion (Section 24.3).

For a supplied daily reference temperature ``T_t`` and contractual base temperature ``T_base``:
    CDD_t = max(T_t - T_base, 0)
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from .enums import TemperatureMethodology, TemperatureUnit, WeatherVariable
from .temperature import convert_absolute_temperature, convert_temperature_difference
from .types import (
    DegreeDayObservation,
    WeatherObservation,
    _coerce_temp_unit,
    _exact_decimal,
)

__all__ = (
    "compute_daily_cdd",
    "compute_cumulative_cdd",
    "convert_cdd_unit",
)

_ZERO = Decimal("0")


def compute_daily_cdd(
    daily_temp: WeatherObservation,
    *,
    observation_id: str,
    base_temperature: Decimal | int | str,
    base_unit: TemperatureUnit | str,
    methodology: TemperatureMethodology | str,
    observation_date: date | None = None,
    allow_forecasts: bool = False,
) -> DegreeDayObservation:
    """Compute daily Cooling Degree Days ``max(T_t - T_base, 0)`` in ``base_unit``."""
    if not isinstance(daily_temp, WeatherObservation):
        raise TypeError("daily_temp must be a WeatherObservation")
    if not allow_forecasts and daily_temp.is_forecast:
        raise ValueError("Cannot compute contractual CDD from forecast observation without allow_forecasts=True")

    unit = _coerce_temp_unit(base_unit)
    t_base = _exact_decimal(base_temperature, "base_temperature")
    t_ref = convert_absolute_temperature(daily_temp.value, daily_temp.unit, unit)
    cdd = max(t_ref - t_base, _ZERO)
    obs_date = observation_date or daily_temp.observation_date
    if obs_date is None:
        raise ValueError("observation_date must be provided either on daily_temp or as an argument")

    return DegreeDayObservation(
        observation_id=observation_id,
        station_reference=daily_temp.station_reference,
        variable=WeatherVariable.COOLING_DEGREE_DAYS,
        observation_date=obs_date,
        degree_days=cdd,
        temperature_unit=unit,
        base_temperature=t_base,
        reference_temperature=t_ref,
        methodology=methodology,
        is_forecast=daily_temp.is_forecast,
        source_observation_id=daily_temp.observation_id,
        source_reference=daily_temp.source_reference,
    )


def convert_cdd_unit(
    cdd_value: Decimal | int | str,
    from_unit: TemperatureUnit | str,
    to_unit: TemperatureUnit | str,
) -> Decimal:
    """Convert a CDD value using pure temperature-difference scaling (9/5 or 5/9, never +32)."""
    return convert_temperature_difference(cdd_value, from_unit, to_unit)


def compute_cumulative_cdd(
    daily_cdds: Sequence[DegreeDayObservation],
    *,
    target_unit: TemperatureUnit | str | None = None,
    allow_forecasts: bool = False,
) -> Decimal:
    """Sum daily CDD observations in ``target_unit``, blocking unpermitted forecast mixing."""
    if not daily_cdds:
        return _ZERO
    if not allow_forecasts and any(d.is_forecast for d in daily_cdds):
        raise ValueError("Cannot mix forecast CDD observations in cumulative CDD settlement without allow_forecasts=True")
    unit = _coerce_temp_unit(target_unit if target_unit is not None else daily_cdds[0].temperature_unit)
    total = _ZERO
    for item in daily_cdds:
        if item.variable is not WeatherVariable.COOLING_DEGREE_DAYS:
            raise ValueError(f"Expected COOLING_DEGREE_DAYS, got {item.variable.value!r}")
        total += convert_temperature_difference(item.degree_days, item.temperature_unit, unit)
    return total
