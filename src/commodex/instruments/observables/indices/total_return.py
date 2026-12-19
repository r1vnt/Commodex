"""Total-return commodity index observable constructors (Section 10.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .index_level import create_index_level
from .types import IndexCategory, IndexObservation, IndexReturnType

__all__ = ("create_total_return_index_observation",)


def create_total_return_index_observation(
    index_id: str,
    *,
    methodology_version: str,
    reference_date: date,
    level: Decimal | int | str,
    collateral_rate_reference: str | None = None,
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> IndexObservation:
    """Create a total-return :class:`IndexObservation` for commodity-linked investment structures."""
    kwargs.pop("category", None)
    kwargs.pop("return_type", None)
    merged_meta = dict(metadata or {})
    if collateral_rate_reference is not None:
        merged_meta["collateral_rate_reference"] = collateral_rate_reference
    return create_index_level(
        index_id,
        methodology_version=methodology_version,
        reference_date=reference_date,
        level=level,
        category=IndexCategory.TOTAL_RETURN,
        return_type=IndexReturnType.TOTAL_RETURN,
        metadata=merged_meta,
        **kwargs,
    )
