"""Total precipitation observations and accumulation (Section 24.1)."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from .enums import PrecipitationKind, WeatherVariable
from .types import WeatherObservation, _non_negative_decimal

__all__ = (
    "create_precipitation_observation",
    "accumulate_precipitation",
)

_ZERO = Decimal("0")
_TO_MM: dict[str, Decimal] = {
    "mm": Decimal("1"),
    "cm": Decimal("10"),
    "m": Decimal("1000"),
    "in": Decimal("25.4"),
}


def _convert_depth(value: Decimal, src_unit: str, dst_unit: str) -> Decimal:
    s = src_unit.strip().lower()
    d = dst_unit.strip().lower()
    if s == d:
        return value
    if s not in _TO_MM or d not in _TO_MM:
        raise ValueError(f"Unsupported precipitation depth unit conversion: {src_unit!r} -> {dst_unit!r}")
    return (value * _TO_MM[s]) / _TO_MM[d]


def create_precipitation_observation(
    observation_id: str,
    *,
    station_reference: str,
    value: Decimal | int | str,
    unit: str = "mm",
    precipitation_kind: PrecipitationKind | str = PrecipitationKind.TOTAL,
    **kwargs: Any,
) -> WeatherObservation:
    """Create a non-negative total precipitation :class:`WeatherObservation`."""
    val = _non_negative_decimal(value, "value")
    kind = (
        precipitation_kind
        if isinstance(precipitation_kind, PrecipitationKind)
        else PrecipitationKind(str(precipitation_kind))
    )
    meta = dict(kwargs.pop("metadata", {}) or {})
    meta.setdefault("precipitation_kind", kind.value)
    kwargs.pop("variable", None)
    return WeatherObservation(
        observation_id=observation_id,
        station_reference=station_reference,
        variable=WeatherVariable.PRECIPITATION,
        value=val,
        unit=unit,
        metadata=meta,
        **kwargs,
    )


def accumulate_precipitation(
    observations: Sequence[WeatherObservation],
    *,
    target_unit: str = "mm",
    allow_forecasts: bool = False,
) -> Decimal:
    """Accumulate precipitation depths in ``target_unit``, guarding against unpermitted forecast mixing."""
    if not allow_forecasts and any(o.is_forecast for o in observations):
        raise ValueError("Cannot mix forecast observations in precipitation accumulation without allow_forecasts=True")
    total = _ZERO
    for obs in observations:
        total += _convert_depth(_non_negative_decimal(obs.value, "value"), obs.unit, target_unit)
    return total
