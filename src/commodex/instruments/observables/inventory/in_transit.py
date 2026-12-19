"""In-transit cargo, vessel, rail, and pipeline inventory constructors (Section 20.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .types import InventoryCategory, InventoryObservation

__all__ = ("create_in_transit_inventory",)


def create_in_transit_inventory(
    inventory_id: str,
    *,
    shipment_reference: str,
    commodity: str,
    value: Decimal | int | str,
    unit: str,
    as_of_date: date,
    transport_mode: str = "vessel",
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> InventoryObservation:
    """Create an in-transit logistical :class:`InventoryObservation`."""
    kwargs.pop("category", None)
    facility_id = kwargs.pop("facility_id", shipment_reference)
    merged = dict(metadata or {})
    merged["transport_mode"] = transport_mode.strip().lower()
    return InventoryObservation(
        inventory_id=inventory_id,
        facility_id=facility_id,
        shipment_reference=shipment_reference,
        commodity=commodity,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        as_of_date=as_of_date,
        category=InventoryCategory.IN_TRANSIT,
        metadata=merged,
        **kwargs,
    )
