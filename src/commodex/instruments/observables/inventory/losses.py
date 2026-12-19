"""Storage and handling loss observation constructors (Section 20.2)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .types import InventoryLossKind, InventoryLossObservation

__all__ = (
    "InventoryLossObservation",
    "create_inventory_loss",
)


def create_inventory_loss(
    loss_id: str,
    *,
    facility_id: str,
    commodity: str,
    value: Decimal | int | str,
    unit: str,
    as_of_date: date,
    loss_kind: InventoryLossKind | str = InventoryLossKind.EVAPORATION,
    **kwargs: Any,
) -> InventoryLossObservation:
    """Create a recognised storage loss :class:`InventoryLossObservation`."""
    return InventoryLossObservation(
        loss_id=loss_id,
        facility_id=facility_id,
        commodity=commodity,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        as_of_date=as_of_date,
        loss_kind=loss_kind,
        **kwargs,
    )
