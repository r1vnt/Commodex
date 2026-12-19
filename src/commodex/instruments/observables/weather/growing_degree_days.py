"""Growing Degree Days (GDD) calculations for agricultural weather contracts (Section 24.3).

For a supplied daily reference temperature ``T_t``, contractual base temperature ``T_base``,
and optional upper developmental cap ``T_cap``:
    GDD_t = max(min(T_t, T_cap) - T_base, 0)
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
    "compute_daily_gdd",
    "compute_cumulative_gdd",
    "convert_gdd_unit",
)

_ZERO = Decimal("0")


def compute_daily_gdd(
    daily_temp: WeatherObservation,
    *,
    observation_id: str,
    base_temperature: Decimal | int | str,
    base_unit: TemperatureUnit | str,
    methodology: TemperatureMethodology | str,
    upper_cap_temperature: Decimal | int | str | None = None,
    observation_date: date | None = None,
    allow_forecasts: bool = False,
) -> DegreeDayObservation:
    """Compute daily Growing Degree Days ``max(min(T_t, T_cap) - T_base, 0)`` in ``base_unit``."""
    if not isinstance(daily_temp, WeatherObservation):
        raise TypeError("daily_temp must be a WeatherObservation")
    if not allow_forecasts and daily_temp.is_forecast:
        raise ValueError("Cannot compute contractual GDD from forecast observation without allow_forecasts=True")

    unit = _coerce_temp_unit(base_unit)
    t_base = _exact_decimal(base_temperature, "base_temperature")
    t_cap = _exact_decimal(upper_cap_temperature, "upper_cap_temperature") if upper_cap_temperature is not None else None
    if t_cap is not None and t_cap < t_base:
        raise ValueError(f"upper_cap_temperature ({t_cap}) cannot be less than base_temperature ({t_base})")

    t_ref = convert_absolute_temperature(daily_temp.value, daily_temp.unit, unit)
    effective_t = min(t_ref, t_cap) if t_cap is not None else t_ref
    gdd = max(effective_t - t_base, _ZERO)
    obs_date = observation_date or daily_temp.observation_date
    if obs_date is None:
        raise ValueError("observation_date must be provided either on daily_temp or as an argument")

    return DegreeDayObservation(
        observation_id=observation_id,
        station_reference=daily_temp.station_reference,
        variable=WeatherVariable.GROWING_DEGREE_DAYS,
        observation_date=obs_date,
        degree_days=gdd,
        temperature_unit=unit,
        base_temperature=t_base,
        reference_temperature=t_ref,
        methodology=methodology,
        upper_cap_temperature=t_cap,
        is_forecast=daily_temp.is_forecast,
        source_observation_id=daily_temp.observation_id,
        source_reference=daily_temp.source_reference,
    )


def convert_gdd_unit(
    gdd_value: Decimal | int | str,
    from_unit: TemperatureUnit | str,
    to_unit: TemperatureUnit | str,
) -> Decimal:
    """Convert a GDD value using pure temperature-difference scaling (9/5 or 5/9, never +32)."""
    return convert_temperature_difference(gdd_value, from_unit, to_unit)


def compute_cumulative_gdd(
    daily_gdds: Sequence[DegreeDayObservation],
    *,
    target_unit: TemperatureUnit | str | None = None,
    allow_forecasts: bool = False,
) -> Decimal:
    """Sum daily GDD observations in ``target_unit``, blocking unpermitted forecast mixing."""
    if not daily_gdds:
        return _ZERO
    if not allow_forecasts and any(d.is_forecast for d in daily_gdds):
        raise ValueError("Cannot mix forecast GDD observations in cumulative GDD settlement without allow_forecasts=True")
    unit = _coerce_temp_unit(target_unit if target_unit is not None else daily_gdds[0].temperature_unit)
    total = _ZERO
    for item in daily_gdds:
        if item.variable is not WeatherVariable.GROWING_DEGREE_DAYS:
            raise ValueError(f"Expected GROWING_DEGREE_DAYS, got {item.variable.value!r}")
        total += convert_temperature_difference(item.degree_days, item.temperature_unit, unit)
    return total
