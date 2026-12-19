"""Nominated and confirmed capacity usage constructors (Section 21.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .types import CapacityCategory, CapacityDimensionKind, CapacityObservation

__all__ = (
    "create_nominated_capacity",
    "create_confirmed_capacity",
)


def create_nominated_capacity(
    capacity_id: str,
    *,
    asset_id: str,
    value: Decimal | int | str,
    unit: str,
    dimension_kind: CapacityDimensionKind | str = CapacityDimensionKind.THROUGHPUT_RATE,
    **kwargs: Any,
) -> CapacityObservation:
    """Create a requested/nominated :class:`CapacityObservation`."""
    kwargs.pop("category", None)
    return CapacityObservation(
        capacity_id=capacity_id,
        asset_id=asset_id,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=CapacityCategory.NOMINATED,
        dimension_kind=dimension_kind,
        **kwargs,
    )


def create_confirmed_capacity(
    capacity_id: str,
    *,
    asset_id: str,
    value: Decimal | int | str,
    unit: str,
    dimension_kind: CapacityDimensionKind | str = CapacityDimensionKind.THROUGHPUT_RATE,
    **kwargs: Any,
) -> CapacityObservation:
    """Create an accepted/confirmed :class:`CapacityObservation`."""
    kwargs.pop("category", None)
    return CapacityObservation(
        capacity_id=capacity_id,
        asset_id=asset_id,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=CapacityCategory.CONFIRMED,
        dimension_kind=dimension_kind,
        **kwargs,
    )
