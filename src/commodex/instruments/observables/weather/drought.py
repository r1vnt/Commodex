"""Externally supplied drought index observations (SPI, SPEI, PDSI) (Section 24.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .enums import DroughtIndexKind, WeatherVariable
from .types import WeatherObservation, _exact_decimal

__all__ = (
    "create_drought_observation",
)


def create_drought_observation(
    observation_id: str,
    *,
    station_reference: str,
    value: Decimal | int | str,
    index_kind: DroughtIndexKind | str = DroughtIndexKind.SPI,
    timescale_months: int | None = None,
    unit: str = "index",
    **kwargs: Any,
) -> WeatherObservation:
    """Create a drought-index :class:`WeatherObservation` (signed values permitted for SPI/SPEI/PDSI)."""
    val = _exact_decimal(value, "value")
    kind = index_kind if isinstance(index_kind, DroughtIndexKind) else DroughtIndexKind(str(index_kind).strip().lower())
    meta = dict(kwargs.pop("metadata", {}) or {})
    meta["drought_index_kind"] = kind.value
    if timescale_months is not None:
        if isinstance(timescale_months, bool) or not isinstance(timescale_months, int) or timescale_months <= 0:
            raise ValueError("timescale_months must be a positive integer")
        meta["timescale_months"] = timescale_months
    kwargs.pop("variable", None)
    return WeatherObservation(
        observation_id=observation_id,
        station_reference=station_reference,
        variable=WeatherVariable.DROUGHT,
        value=val,
        unit=unit,
        metadata=meta,
        **kwargs,
    )
