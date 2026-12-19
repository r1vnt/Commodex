"""Contractually booked capacity constructors (Section 21.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .types import CapacityCategory, CapacityDimensionKind, CapacityFirmness, CapacityObservation

__all__ = ("create_booked_capacity",)


def create_booked_capacity(
    capacity_id: str,
    *,
    asset_id: str,
    value: Decimal | int | str,
    unit: str,
    dimension_kind: CapacityDimensionKind | str = CapacityDimensionKind.THROUGHPUT_RATE,
    firmness: CapacityFirmness | str = CapacityFirmness.FIRM,
    **kwargs: Any,
) -> CapacityObservation:
    """Create a contractually booked :class:`CapacityObservation`."""
    kwargs.pop("category", None)
    return CapacityObservation(
        capacity_id=capacity_id,
        asset_id=asset_id,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=CapacityCategory.BOOKED,
        dimension_kind=dimension_kind,
        firmness=firmness,
        **kwargs,
    )
