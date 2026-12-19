"""Opening inventory observation constructors (Section 20.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .types import InventoryCategory, InventoryObservation

__all__ = ("create_opening_inventory",)


def create_opening_inventory(
    inventory_id: str,
    *,
    facility_id: str,
    commodity: str,
    value: Decimal | int | str,
    unit: str,
    as_of_date: date,
    **kwargs: Any,
) -> InventoryObservation:
    """Create an opening inventory :class:`InventoryObservation` for storage reconciliation."""
    kwargs.pop("category", None)
    return InventoryObservation(
        inventory_id=inventory_id,
        facility_id=facility_id,
        commodity=commodity,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        as_of_date=as_of_date,
        category=InventoryCategory.OPENING,
        **kwargs,
    )
