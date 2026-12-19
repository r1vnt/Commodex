"""Freight index observable constructors (Section 10.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .index_level import create_index_level
from .types import IndexCategory, IndexObservation, IndexReturnType

__all__ = ("create_freight_index_observation",)


def create_freight_index_observation(
    index_id: str,
    *,
    methodology_version: str,
    reference_date: date,
    level: Decimal | int | str,
    vessel_class: str | None = None,
    route_code: str | None = None,
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> IndexObservation:
    """Create a maritime/freight :class:`IndexObservation` for freight agreements."""
    kwargs.pop("category", None)
    kwargs.pop("return_type", None)
    merged_meta = dict(metadata or {})
    if vessel_class is not None:
        merged_meta["vessel_class"] = vessel_class
    if route_code is not None:
        merged_meta["route_code"] = route_code
    return create_index_level(
        index_id,
        methodology_version=methodology_version,
        reference_date=reference_date,
        level=level,
        category=IndexCategory.FREIGHT,
        return_type=IndexReturnType.LEVEL,
        metadata=merged_meta,
        **kwargs,
    )
