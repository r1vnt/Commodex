"""Contractually reserved inventory constructors (Section 20.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .types import InventoryCategory, InventoryObservation

__all__ = ("create_reserved_inventory",)


def create_reserved_inventory(
    inventory_id: str,
    *,
    facility_id: str,
    commodity: str,
    value: Decimal | int | str,
    unit: str,
    as_of_date: date,
    contract_reference: str | None = None,
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> InventoryObservation:
    """Create a contractually reserved :class:`InventoryObservation`."""
    kwargs.pop("category", None)
    merged = dict(metadata or {})
    if contract_reference is not None:
        merged["contract_reference"] = contract_reference
    return InventoryObservation(
        inventory_id=inventory_id,
        facility_id=facility_id,
        commodity=commodity,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        as_of_date=as_of_date,
        category=InventoryCategory.RESERVED,
        metadata=merged,
        **kwargs,
    )
