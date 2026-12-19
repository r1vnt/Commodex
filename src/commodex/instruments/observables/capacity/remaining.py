"""Remaining unused capacity constructors and basis-checked subtraction (Section 21.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from ..enums import ObservationOrigin
from .types import CapacityCategory, CapacityDimensionKind, CapacityObservation

__all__ = (
    "create_remaining_capacity",
    "compute_remaining_capacity",
)

_ZERO = Decimal("0")


def create_remaining_capacity(
    capacity_id: str,
    *,
    asset_id: str,
    value: Decimal | int | str,
    unit: str,
    dimension_kind: CapacityDimensionKind | str = CapacityDimensionKind.THROUGHPUT_RATE,
    **kwargs: Any,
) -> CapacityObservation:
    """Create an observed remaining unused :class:`CapacityObservation`."""
    kwargs.pop("category", None)
    return CapacityObservation(
        capacity_id=capacity_id,
        asset_id=asset_id,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=CapacityCategory.REMAINING,
        dimension_kind=dimension_kind,
        **kwargs,
    )


def compute_remaining_capacity(
    total_or_available: CapacityObservation,
    committed_or_used: CapacityObservation,
    *,
    capacity_id: str,
    basis_label: str = "available_minus_booked",
    allow_floor_at_zero: bool = False,
) -> CapacityObservation:
    """Compute remaining capacity ``total_or_available - committed_or_used`` enforcing identical dimension kind."""
    if not isinstance(total_or_available, CapacityObservation) or not isinstance(committed_or_used, CapacityObservation):
        raise TypeError("Both arguments must be CapacityObservation instances")
    if total_or_available.dimension_kind is not committed_or_used.dimension_kind:
        raise ValueError(
            f"Cannot subtract {committed_or_used.dimension_kind.value!r} from "
            f"{total_or_available.dimension_kind.value!r}; stock and throughput-rate capacities are dimensionally distinct"
        )

    if committed_or_used.unit.strip().lower() == total_or_available.unit.strip().lower():
        used_val = committed_or_used.value
    else:
        q = convert_units(Quantity(committed_or_used.value, committed_or_used.unit), total_or_available.unit)
        used_val = q.magnitude if isinstance(q.magnitude, Decimal) else Decimal(str(q.magnitude))

    rem = total_or_available.value - used_val
    if rem < _ZERO:
        if not allow_floor_at_zero:
            raise ValueError(
                f"Committed/used capacity ({used_val} {total_or_available.unit}) exceeds "
                f"available ({total_or_available.value} {total_or_available.unit})"
            )
        rem = _ZERO

    return CapacityObservation(
        capacity_id=capacity_id,
        asset_id=total_or_available.asset_id,
        value=rem,
        unit=total_or_available.unit,
        category=CapacityCategory.REMAINING,
        dimension_kind=total_or_available.dimension_kind,
        asset_kind=total_or_available.asset_kind,
        commodity=total_or_available.commodity,
        direction=total_or_available.direction,
        interval=total_or_available.interval or committed_or_used.interval,
        as_of_date=total_or_available.as_of_date or committed_or_used.as_of_date,
        origin=ObservationOrigin.CALCULATED,
        metadata={
            "basis_label": basis_label,
            "reference_capacity_id": total_or_available.capacity_id,
            "committed_capacity_id": committed_or_used.capacity_id,
        },
    )
