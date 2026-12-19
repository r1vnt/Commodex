"""Snowfall observations for snow-linked weather derivatives and hydro contracts (Section 24.1)."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from .enums import WeatherVariable
from .precipitation import accumulate_precipitation
from .types import WeatherObservation, _non_negative_decimal

__all__ = (
    "create_snowfall_observation",
    "accumulate_snowfall",
)


def create_snowfall_observation(
    observation_id: str,
    *,
    station_reference: str,
    value: Decimal | int | str,
    unit: str = "cm",
    **kwargs: Any,
) -> WeatherObservation:
    """Create a non-negative snowfall :class:`WeatherObservation`."""
    val = _non_negative_decimal(value, "value")
    kwargs.pop("variable", None)
    return WeatherObservation(
        observation_id=observation_id,
        station_reference=station_reference,
        variable=WeatherVariable.SNOWFALL,
        value=val,
        unit=unit,
        **kwargs,
    )


def accumulate_snowfall(
    observations: Sequence[WeatherObservation],
    *,
    target_unit: str = "cm",
    allow_forecasts: bool = False,
) -> Decimal:
    """Accumulate snowfall depth observations in ``target_unit``."""
    return accumulate_precipitation(observations, target_unit=target_unit, allow_forecasts=allow_forecasts)
