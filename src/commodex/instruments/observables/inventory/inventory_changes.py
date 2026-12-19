"""Inventory change calculations across comparable observations (Section 20.1)."""

from __future__ import annotations

from decimal import Decimal

from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from .types import InventoryCategory, InventoryChangeObservation, InventoryObservation

__all__ = (
    "InventoryChangeObservation",
    "compute_inventory_change",
)

_COMPARABLE_OPEN_CLOSE = {InventoryCategory.OPENING, InventoryCategory.CLOSING}


def compute_inventory_change(
    opening: InventoryObservation,
    closing: InventoryObservation,
    *,
    change_id: str,
    target_unit: str | None = None,
) -> InventoryChangeObservation:
    """Compute exact inventory change ``closing - opening`` verifying comparable facility, commodity, and category."""
    if not isinstance(opening, InventoryObservation) or not isinstance(closing, InventoryObservation):
        raise TypeError("opening and closing must be InventoryObservation instances")
    if opening.facility_id != closing.facility_id:
        raise ValueError(f"Facility mismatch ({opening.facility_id!r} vs {closing.facility_id!r})")
    if opening.commodity.lower() != closing.commodity.lower():
        raise ValueError(f"Commodity mismatch ({opening.commodity!r} vs {closing.commodity!r})")
    if opening.category is not closing.category and not (
        opening.category in _COMPARABLE_OPEN_CLOSE and closing.category in _COMPARABLE_OPEN_CLOSE
    ):
        raise ValueError(
            f"Incompatible inventory categories ({opening.category.value!r} vs {closing.category.value!r}); "
            "refusing to subtract non-comparable inventory classifications"
        )
    if closing.as_of_date < opening.as_of_date:
        raise ValueError(f"Closing date ({closing.as_of_date}) precedes opening date ({opening.as_of_date})")

    unit = target_unit or opening.unit
    v_open = (
        opening.value
        if opening.unit.strip().lower() == unit.strip().lower()
        else Decimal(str(convert_units(Quantity(opening.value, opening.unit), unit).magnitude))
    )
    v_close = (
        closing.value
        if closing.unit.strip().lower() == unit.strip().lower()
        else Decimal(str(convert_units(Quantity(closing.value, closing.unit), unit).magnitude))
    )

    return InventoryChangeObservation(
        change_id=change_id,
        facility_id=opening.facility_id,
        commodity=opening.commodity,
        category=closing.category,
        start_date=opening.as_of_date,
        end_date=closing.as_of_date,
        opening_value=v_open,
        closing_value=v_close,
        change=v_close - v_open,
        unit=unit,
        metadata={
            "opening_inventory_id": opening.inventory_id,
            "closing_inventory_id": closing.inventory_id,
        },
    )
