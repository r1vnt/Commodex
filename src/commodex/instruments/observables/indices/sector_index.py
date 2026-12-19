"""Sector commodity index observable constructors (Section 10.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .index_level import create_index_level
from .types import IndexCategory, IndexObservation, IndexReturnType

__all__ = ("create_sector_index_observation",)


def create_sector_index_observation(
    index_id: str,
    *,
    sector: str,
    methodology_version: str,
    reference_date: date,
    level: Decimal | int | str,
    return_type: IndexReturnType | str = IndexReturnType.SPOT_PRICE,
    **kwargs: Any,
) -> IndexObservation:
    """Create a sector-level (e.g. energy, metals, agriculture) :class:`IndexObservation`."""
    kwargs.pop("category", None)
    return create_index_level(
        index_id,
        methodology_version=methodology_version,
        reference_date=reference_date,
        level=level,
        category=IndexCategory.SECTOR,
        return_type=return_type,
        sector=sector,
        **kwargs,
    )
