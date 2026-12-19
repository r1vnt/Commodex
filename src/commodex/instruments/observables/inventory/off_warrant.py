"""Off-warrant warehouse inventory constructors (Section 20.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .types import InventoryCategory, InventoryObservation

__all__ = ("create_off_warrant_inventory",)


def create_off_warrant_inventory(
    inventory_id: str,
    *,
    warehouse_id: str,
    commodity: str,
    value: Decimal | int | str,
    unit: str,
    as_of_date: date,
    **kwargs: Any,
) -> InventoryObservation:
    """Create an off-warrant warehouse :class:`InventoryObservation` (distinct from on-warrant stock)."""
    kwargs.pop("category", None)
    facility_id = kwargs.pop("facility_id", warehouse_id)
    return InventoryObservation(
        inventory_id=inventory_id,
        facility_id=facility_id,
        warehouse_id=warehouse_id,
        commodity=commodity,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        as_of_date=as_of_date,
        category=InventoryCategory.OFF_WARRANT,
        **kwargs,
    )
