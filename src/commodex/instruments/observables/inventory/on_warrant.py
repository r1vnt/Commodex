"""On-warrant exchange warehouse inventory constructors (Section 20.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .types import InventoryCategory, InventoryObservation

__all__ = ("create_on_warrant_inventory",)


def create_on_warrant_inventory(
    inventory_id: str,
    *,
    warehouse_id: str,
    commodity: str,
    value: Decimal | int | str,
    unit: str,
    as_of_date: date,
    warrant_status: str = "live",
    warrant_reference: str | None = None,
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> InventoryObservation:
    """Create an on-warrant warehouse :class:`InventoryObservation` (live or cancelled warrant status)."""
    kwargs.pop("category", None)
    facility_id = kwargs.pop("facility_id", warehouse_id)
    merged = dict(metadata or {})
    merged["warrant_status"] = warrant_status.strip().lower()
    return InventoryObservation(
        inventory_id=inventory_id,
        facility_id=facility_id,
        warehouse_id=warehouse_id,
        warrant_reference=warrant_reference,
        commodity=commodity,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        as_of_date=as_of_date,
        category=InventoryCategory.ON_WARRANT,
        metadata=merged,
        **kwargs,
    )
