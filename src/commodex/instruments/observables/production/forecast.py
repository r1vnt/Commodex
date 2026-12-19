"""Production forecast observations strictly separated from actual production (Section 19.1)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from ..enums import ObservationOrigin
from .types import (
    ProductionBasisKind,
    ProductionCategory,
    ProductionMeasurementKind,
    ProductionObservation,
)

__all__ = ("create_production_forecast",)


def create_production_forecast(
    production_id: str,
    *,
    asset_id: str,
    commodity: str,
    value: Decimal | int | str,
    unit: str,
    forecast_issued_at: datetime,
    category: ProductionCategory | str = ProductionCategory.PLANT_OUTPUT,
    measurement_kind: ProductionMeasurementKind | str = ProductionMeasurementKind.VOLUME,
    percentile: str | None = None,
    model_reference: str | None = None,
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> ProductionObservation:
    """Create a forecast :class:`ProductionObservation` (``basis_kind=FORECAST``; never conflated with actuals)."""
    kwargs.pop("basis_kind", None)
    kwargs.pop("origin", None)
    merged = dict(metadata or {})
    if percentile is not None:
        merged["percentile"] = percentile
    if model_reference is not None:
        merged["model_reference"] = model_reference
    return ProductionObservation(
        production_id=production_id,
        asset_id=asset_id,
        commodity=commodity,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=category,
        basis_kind=ProductionBasisKind.FORECAST,
        measurement_kind=measurement_kind,
        forecast_issued_at=forecast_issued_at,
        origin=ObservationOrigin.ESTIMATED,
        metadata=merged,
        **kwargs,
    )
