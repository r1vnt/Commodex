"""Cumulative Average Temperature (CAT) index calculations (Section 24.1)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from ..enums import ObservationOrigin
from .enums import TemperatureUnit, WeatherVariable
from .temperature import convert_absolute_temperature
from .types import WeatherObservation, _coerce_temp_unit

__all__ = (
    "compute_cumulative_average_temperature",
)

_ZERO = Decimal("0")


def compute_cumulative_average_temperature(
    daily_temperatures: Sequence[WeatherObservation],
    *,
    observation_id: str,
    target_unit: TemperatureUnit | str = TemperatureUnit.CELSIUS,
    observation_date: date | None = None,
    allow_forecasts: bool = False,
) -> WeatherObservation:
    """Compute Cumulative Average Temperature (CAT = sum of daily reference temperatures) in ``target_unit``."""
    if not daily_temperatures:
        raise ValueError("daily_temperatures cannot be empty")
    if not allow_forecasts and any(o.is_forecast for o in daily_temperatures):
        raise ValueError("Cannot mix forecast observations in CAT calculation without allow_forecasts=True")

    unit = _coerce_temp_unit(target_unit)
    total = sum(
        (convert_absolute_temperature(o.value, o.unit, unit) for o in daily_temperatures),
        _ZERO,
    )
    station = daily_temperatures[0].station_reference
    end_date = observation_date or daily_temperatures[-1].observation_date
    return WeatherObservation(
        observation_id=observation_id,
        station_reference=station,
        variable=WeatherVariable.CUMULATIVE_TEMPERATURE,
        value=total,
        unit=unit.value,
        observation_date=end_date,
        is_forecast=any(o.is_forecast for o in daily_temperatures),
        origin=ObservationOrigin.CALCULATED,
        metadata={"day_count": len(daily_temperatures)},
    )
