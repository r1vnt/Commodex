"""Soil moisture observations for agricultural and drought-linked contracts (Section 24.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .enums import WeatherVariable
from .types import WeatherObservation, _non_negative_decimal, _positive_decimal

__all__ = (
    "create_soil_moisture_observation",
)


def create_soil_moisture_observation(
    observation_id: str,
    *,
    station_reference: str,
    value: Decimal | int | str,
    unit: str = "m3/m3",
    depth_cm: Decimal | int | str | None = None,
    **kwargs: Any,
) -> WeatherObservation:
    """Create a non-negative soil moisture :class:`WeatherObservation` (with optional sensor depth in cm)."""
    val = _non_negative_decimal(value, "value")
    if unit.strip().lower() == "m3/m3" and val > Decimal("1"):
        raise ValueError(f"Volumetric soil moisture (m3/m3) cannot exceed 1.0 (got {val})")
    if unit.strip() == "%" and val > Decimal("100"):
        raise ValueError(f"Percentage soil moisture cannot exceed 100% (got {val})")
    meta = dict(kwargs.pop("metadata", {}) or {})
    if depth_cm is not None:
        meta["depth_cm"] = str(_positive_decimal(depth_cm, "depth_cm"))
    kwargs.pop("variable", None)
    return WeatherObservation(
        observation_id=observation_id,
        station_reference=station_reference,
        variable=WeatherVariable.SOIL_MOISTURE,
        value=val,
        unit=unit,
        metadata=meta,
        **kwargs,
    )
