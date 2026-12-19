"""Operational capacity restriction observation constructors (Section 21.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .types import CapacityCategory, CapacityDimensionKind, CapacityObservation

__all__ = ("create_restricted_capacity",)


def create_restricted_capacity(
    capacity_id: str,
    *,
    asset_id: str,
    value: Decimal | int | str,
    unit: str,
    restriction_type: str | None = None,
    authority: str | None = None,
    dimension_kind: CapacityDimensionKind | str = CapacityDimensionKind.THROUGHPUT_RATE,
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> CapacityObservation:
    """Create a restricted capacity observation capping usable capacity under an operational limitation."""
    kwargs.pop("category", None)
    merged = dict(metadata or {})
    if restriction_type is not None:
        merged["restriction_type"] = restriction_type
    if authority is not None:
        merged["authority"] = authority
    return CapacityObservation(
        capacity_id=capacity_id,
        asset_id=asset_id,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=CapacityCategory.RESTRICTED,
        dimension_kind=dimension_kind,
        metadata=merged,
        **kwargs,
    )
