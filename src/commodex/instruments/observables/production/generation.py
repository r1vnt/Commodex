"""Electricity generation and generation-capacity observations for PPAs (Section 19.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .types import (
    ProductionBasisKind,
    ProductionCategory,
    ProductionMeasurementKind,
    ProductionObservation,
)

__all__ = (
    "create_electricity_generation",
    "create_generation_capacity",
)


def create_electricity_generation(
    production_id: str,
    *,
    asset_id: str,
    value: Decimal | int | str,
    unit: str = "MWh",
    technology: str | None = None,
    basis_kind: ProductionBasisKind | str = ProductionBasisKind.ACTUAL,
    measurement_kind: ProductionMeasurementKind | str = ProductionMeasurementKind.VOLUME,
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> ProductionObservation:
    """Create an electricity generation :class:`ProductionObservation` (e.g. pay-as-produced PPA)."""
    kwargs.pop("category", None)
    kwargs.pop("commodity", None)
    merged = dict(metadata or {})
    if technology is not None:
        merged["technology"] = technology
    return ProductionObservation(
        production_id=production_id,
        asset_id=asset_id,
        commodity="electricity",
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=ProductionCategory.GENERATION,
        basis_kind=basis_kind,
        measurement_kind=measurement_kind,
        metadata=merged,
        **kwargs,
    )


def create_generation_capacity(
    production_id: str,
    *,
    asset_id: str,
    value: Decimal | int | str,
    unit: str = "MW",
    technology: str | None = None,
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> ProductionObservation:
    """Create a maximum theoretical nameplate generation capacity observation (distinct from actual generation)."""
    kwargs.pop("category", None)
    kwargs.pop("basis_kind", None)
    kwargs.pop("measurement_kind", None)
    kwargs.pop("commodity", None)
    merged = dict(metadata or {})
    if technology is not None:
        merged["technology"] = technology
    return ProductionObservation(
        production_id=production_id,
        asset_id=asset_id,
        commodity="electricity",
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=ProductionCategory.GENERATION,
        basis_kind=ProductionBasisKind.THEORETICAL_CAPACITY,
        measurement_kind=ProductionMeasurementKind.RATE,
        metadata=merged,
        **kwargs,
    )
