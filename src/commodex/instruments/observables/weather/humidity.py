"""Relative and specific humidity observations (Section 24.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .enums import WeatherVariable
from .types import WeatherObservation, _non_negative_decimal

__all__ = (
    "create_humidity_observation",
)


def create_humidity_observation(
    observation_id: str,
    *,
    station_reference: str,
    value: Decimal | int | str,
    unit: str = "%",
    **kwargs: Any,
) -> WeatherObservation:
    """Create a humidity :class:`WeatherObservation` (relative humidity validated to ``[0, 100]%``)."""
    val = _non_negative_decimal(value, "value")
    if unit.strip() == "%" and val > Decimal("100"):
        raise ValueError(f"Relative humidity cannot exceed 100% (got {val})")
    kwargs.pop("variable", None)
    return WeatherObservation(
        observation_id=observation_id,
        station_reference=station_reference,
        variable=WeatherVariable.HUMIDITY,
        value=val,
        unit=unit,
        **kwargs,
    )
