"""Wind direction observations in compass degrees [0, 360] (Section 24.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .enums import WeatherVariable
from .types import WeatherObservation, _non_negative_decimal

__all__ = (
    "create_wind_direction_observation",
    "compass_sector",
)

_CARDINAL_8 = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


def create_wind_direction_observation(
    observation_id: str,
    *,
    station_reference: str,
    degrees: Decimal | int | str,
    is_calm: bool = False,
    **kwargs: Any,
) -> WeatherObservation:
    """Create a wind-direction :class:`WeatherObservation` in compass degrees ``[0, 360]``."""
    deg = _non_negative_decimal(degrees, "degrees")
    if deg > Decimal("360"):
        raise ValueError(f"Wind direction degrees must be in [0, 360] (got {deg})")
    if not isinstance(is_calm, bool):
        raise TypeError("is_calm must be a bool")
    meta = dict(kwargs.pop("metadata", {}) or {})
    meta["is_calm"] = is_calm
    kwargs.pop("variable", None)
    return WeatherObservation(
        observation_id=observation_id,
        station_reference=station_reference,
        variable=WeatherVariable.WIND_DIRECTION,
        value=deg,
        unit="deg",
        metadata=meta,
        **kwargs,
    )


def compass_sector(degrees: Decimal | int | str) -> str:
    """Map compass bearing in ``[0, 360]`` to an 8-point cardinal sector (N, NE, E, ...)."""
    deg = _non_negative_decimal(degrees, "degrees")
    if deg > Decimal("360"):
        raise ValueError(f"degrees must be in [0, 360] (got {deg})")
    idx = int(((deg % Decimal("360")) + Decimal("22.5")) // Decimal("45")) % 8
    return _CARDINAL_8[idx]
