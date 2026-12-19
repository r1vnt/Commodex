"""Strategic reserve inventory observation constructors (Section 20.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .types import InventoryCategory, InventoryObservation

__all__ = ("create_strategic_inventory",)


def create_strategic_inventory(
    inventory_id: str,
    *,
    facility_id: str,
    commodity: str,
    value: Decimal | int | str,
    unit: str,
    as_of_date: date,
    reserve_authority: str | None = None,
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> InventoryObservation:
    """Create an externally reported strategic reserve :class:`InventoryObservation`."""
    kwargs.pop("category", None)
    merged = dict(metadata or {})
    if reserve_authority is not None:
        merged["reserve_authority"] = reserve_authority
    return InventoryObservation(
        inventory_id=inventory_id,
        facility_id=facility_id,
        commodity=commodity,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        as_of_date=as_of_date,
        category=InventoryCategory.STRATEGIC,
        metadata=merged,
        **kwargs,
    )
