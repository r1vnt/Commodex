"""Solar irradiance observations (GHI, DNI, DHI) for solar power contracts (Section 24.1)."""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum
from typing import Any

from .enums import WeatherVariable
from .types import WeatherObservation, _non_negative_decimal

__all__ = (
    "IrradianceComponent",
    "create_solar_irradiance_observation",
)


class IrradianceComponent(StrEnum):
    """Solar radiation measurement component."""

    GHI = "ghi"  # Global Horizontal Irradiance
    DNI = "dni"  # Direct Normal Irradiance
    DHI = "dhi"  # Diffuse Horizontal Irradiance
    POA = "poa"  # Plane of Array Irradiance


def create_solar_irradiance_observation(
    observation_id: str,
    *,
    station_reference: str,
    value: Decimal | int | str,
    unit: str = "W/m2",
    component: IrradianceComponent | str = IrradianceComponent.GHI,
    **kwargs: Any,
) -> WeatherObservation:
    """Create a non-negative solar irradiance :class:`WeatherObservation`."""
    val = _non_negative_decimal(value, "value")
    comp = component if isinstance(component, IrradianceComponent) else IrradianceComponent(str(component).strip().lower())
    meta = dict(kwargs.pop("metadata", {}) or {})
    meta["irradiance_component"] = comp.value
    kwargs.pop("variable", None)
    return WeatherObservation(
        observation_id=observation_id,
        station_reference=station_reference,
        variable=WeatherVariable.SOLAR_IRRADIANCE,
        value=val,
        unit=unit,
        metadata=meta,
        **kwargs,
    )
