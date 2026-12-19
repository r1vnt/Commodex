"""Actual operational utilised capacity and utilisation-ratio helpers (Section 21.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from .types import CapacityCategory, CapacityDimensionKind, CapacityObservation

__all__ = (
    "create_utilised_capacity",
    "compute_utilisation_ratio",
)


def create_utilised_capacity(
    capacity_id: str,
    *,
    asset_id: str,
    value: Decimal | int | str,
    unit: str,
    dimension_kind: CapacityDimensionKind | str = CapacityDimensionKind.THROUGHPUT_RATE,
    **kwargs: Any,
) -> CapacityObservation:
    """Create an actual operationally utilised :class:`CapacityObservation`."""
    kwargs.pop("category", None)
    return CapacityObservation(
        capacity_id=capacity_id,
        asset_id=asset_id,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=CapacityCategory.UTILISED,
        dimension_kind=dimension_kind,
        **kwargs,
    )


def compute_utilisation_ratio(
    utilised: CapacityObservation,
    reference_capacity: CapacityObservation,
) -> Decimal:
    """Compute exact utilisation ratio ``utilised / reference_capacity`` verifying identical dimension kind."""
    if not isinstance(utilised, CapacityObservation) or not isinstance(reference_capacity, CapacityObservation):
        raise TypeError("Both arguments must be CapacityObservation instances")
    if utilised.dimension_kind is not reference_capacity.dimension_kind:
        raise ValueError(
            f"Cannot compute utilisation across stock ({utilised.dimension_kind.value}) and "
            f"throughput rate ({reference_capacity.dimension_kind.value})"
        )
    if reference_capacity.value <= Decimal("0"):
        raise ValueError("reference_capacity must be strictly positive")

    if utilised.unit.strip().lower() == reference_capacity.unit.strip().lower():
        u_val = utilised.value
    else:
        q = convert_units(Quantity(utilised.value, utilised.unit), reference_capacity.unit)
        u_val = q.magnitude if isinstance(q.magnitude, Decimal) else Decimal(str(q.magnitude))
    return u_val / reference_capacity.value
