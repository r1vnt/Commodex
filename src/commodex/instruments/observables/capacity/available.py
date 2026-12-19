"""Currently usable available capacity constructors and outage/derating netting (Section 21.1)."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from ..enums import ObservationOrigin
from .types import CapacityCategory, CapacityDimensionKind, CapacityObservation

__all__ = (
    "create_available_capacity",
    "compute_effective_available_capacity",
)

_ZERO = Decimal("0")


def create_available_capacity(
    capacity_id: str,
    *,
    asset_id: str,
    value: Decimal | int | str,
    unit: str,
    dimension_kind: CapacityDimensionKind | str = CapacityDimensionKind.THROUGHPUT_RATE,
    **kwargs: Any,
) -> CapacityObservation:
    """Create a currently usable available :class:`CapacityObservation`."""
    kwargs.pop("category", None)
    return CapacityObservation(
        capacity_id=capacity_id,
        asset_id=asset_id,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=CapacityCategory.AVAILABLE,
        dimension_kind=dimension_kind,
        **kwargs,
    )


def _align(obs: CapacityObservation, target_unit: str, expected_dim: CapacityDimensionKind) -> Decimal:
    if obs.dimension_kind is not expected_dim:
        raise ValueError(
            f"Dimension mismatch on {obs.capacity_id!r}: expected {expected_dim.value!r}, "
            f"got {obs.dimension_kind.value!r} (cannot mix stock capacity and throughput rate)"
        )
    if obs.unit.strip().lower() == target_unit.strip().lower():
        return obs.value
    q = convert_units(Quantity(obs.value, obs.unit), target_unit)
    return q.magnitude if isinstance(q.magnitude, Decimal) else Decimal(str(q.magnitude))


def compute_effective_available_capacity(
    technical: CapacityObservation,
    *,
    capacity_id: str,
    outages: Sequence[CapacityObservation] = (),
    deratings: Sequence[CapacityObservation] = (),
    restrictions: Sequence[CapacityObservation] = (),
) -> CapacityObservation:
    """Derive effective available capacity from ``technical`` net of outages, deratings, and restrictions."""
    if not isinstance(technical, CapacityObservation) or technical.category is not CapacityCategory.TECHNICAL:
        raise ValueError("technical must be a CapacityObservation with category=TECHNICAL")

    unit = technical.unit
    dim = technical.dimension_kind
    deductions = _ZERO
    for item in (*outages, *deratings):
        deductions += _align(item, unit, dim)

    avail = max(_ZERO, technical.value - deductions)
    for r in restrictions:
        avail = min(avail, _align(r, unit, dim))

    return CapacityObservation(
        capacity_id=capacity_id,
        asset_id=technical.asset_id,
        value=avail,
        unit=unit,
        category=CapacityCategory.AVAILABLE,
        dimension_kind=dim,
        asset_kind=technical.asset_kind,
        commodity=technical.commodity,
        direction=technical.direction,
        interval=technical.interval,
        as_of_date=technical.as_of_date,
        origin=ObservationOrigin.CALCULATED,
        metadata={
            "technical_capacity": str(technical.value),
            "outage_and_derating_deductions": str(deductions),
            "restriction_count": len(restrictions),
        },
    )
