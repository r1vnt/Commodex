"""Weather index observable constructors (Section 10.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .index_level import create_index_level
from .types import IndexCategory, IndexCurrencyTreatment, IndexObservation, IndexReturnType

__all__ = ("create_weather_index_observation",)


def create_weather_index_observation(
    index_id: str,
    *,
    methodology_version: str,
    reference_date: date,
    level: Decimal | int | str,
    metric_kind: str | None = None,
    station_id: str | None = None,
    unit: str | None = None,
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> IndexObservation:
    """Create a weather (e.g. HDD, CDD, precipitation, wind) :class:`IndexObservation`."""
    kwargs.pop("category", None)
    kwargs.setdefault("currency_treatment", IndexCurrencyTreatment.DIMENSIONLESS)
    merged_meta = dict(metadata or {})
    if metric_kind is not None:
        merged_meta["metric_kind"] = metric_kind
    if station_id is not None:
        merged_meta["station_id"] = station_id
    return create_index_level(
        index_id,
        methodology_version=methodology_version,
        reference_date=reference_date,
        level=level,
        category=IndexCategory.WEATHER,
        return_type=IndexReturnType.LEVEL,
        unit=unit,
        metadata=merged_meta,
        **kwargs,
    )
