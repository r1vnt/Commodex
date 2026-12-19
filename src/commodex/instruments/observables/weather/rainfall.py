"""Rainfall observations for agricultural, hydro, and weather contracts (Section 24.1)."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from .enums import WeatherVariable
from .precipitation import accumulate_precipitation
from .types import WeatherObservation, _non_negative_decimal

__all__ = (
    "create_rainfall_observation",
    "accumulate_rainfall",
)


def create_rainfall_observation(
    observation_id: str,
    *,
    station_reference: str,
    value: Decimal | int | str,
    unit: str = "mm",
    **kwargs: Any,
) -> WeatherObservation:
    """Create a non-negative rainfall :class:`WeatherObservation`."""
    val = _non_negative_decimal(value, "value")
    kwargs.pop("variable", None)
    return WeatherObservation(
        observation_id=observation_id,
        station_reference=station_reference,
        variable=WeatherVariable.RAINFALL,
        value=val,
        unit=unit,
        **kwargs,
    )


def accumulate_rainfall(
    observations: Sequence[WeatherObservation],
    *,
    target_unit: str = "mm",
    allow_forecasts: bool = False,
) -> Decimal:
    """Accumulate rainfall observations in ``target_unit``."""
    return accumulate_precipitation(observations, target_unit=target_unit, allow_forecasts=allow_forecasts)
