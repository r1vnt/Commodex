"""Broad commodity price index observable constructors (Section 10.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .index_level import create_index_level
from .types import IndexCategory, IndexObservation, IndexReturnType

__all__ = ("create_commodity_index_observation",)


def create_commodity_index_observation(
    index_id: str,
    *,
    methodology_version: str,
    reference_date: date,
    level: Decimal | int | str,
    return_type: IndexReturnType | str = IndexReturnType.SPOT_PRICE,
    **kwargs: Any,
) -> IndexObservation:
    """Create a broad commodity :class:`IndexObservation` for commodity derivative settlement."""
    kwargs.pop("category", None)
    return create_index_level(
        index_id,
        methodology_version=methodology_version,
        reference_date=reference_date,
        level=level,
        category=IndexCategory.COMMODITY,
        return_type=return_type,
        **kwargs,
    )
