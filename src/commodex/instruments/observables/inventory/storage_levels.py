"""Storage fill-level observations separating working and cushion inventory (Section 20)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .types import StorageLevelObservation

__all__ = (
    "StorageLevelObservation",
    "create_storage_level_observation",
)


def create_storage_level_observation(
    storage_level_id: str,
    *,
    facility_id: str,
    commodity: str,
    as_of_date: date,
    working_inventory: Decimal | int | str,
    working_capacity: Decimal | int | str,
    unit: str,
    cushion_inventory: Decimal | int | str | None = None,
    **kwargs: Any,
) -> StorageLevelObservation:
    """Create a :class:`StorageLevelObservation` computing fill fraction from working inventory only."""
    return StorageLevelObservation(
        storage_level_id=storage_level_id,
        facility_id=facility_id,
        commodity=commodity,
        as_of_date=as_of_date,
        working_inventory=working_inventory,  # type: ignore[arg-type]
        working_capacity=working_capacity,  # type: ignore[arg-type]
        unit=unit,
        cushion_inventory=cushion_inventory,  # type: ignore[arg-type]
        **kwargs,
    )
