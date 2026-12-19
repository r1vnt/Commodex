"""Outage-unavailable capacity observation constructors (Section 21.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .types import (
    CapacityCategory,
    CapacityDimensionKind,
    CapacityObservation,
    OutageKind,
)

__all__ = ("create_outage_capacity",)


def create_outage_capacity(
    capacity_id: str,
    *,
    asset_id: str,
    value: Decimal | int | str,
    unit: str,
    outage_kind: OutageKind | str = OutageKind.UNPLANNED,
    outage_event_id: str | None = None,
    dimension_kind: CapacityDimensionKind | str = CapacityDimensionKind.THROUGHPUT_RATE,
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> CapacityObservation:
    """Create a capacity-outage observation representing capacity unavailable due to an outage."""
    kwargs.pop("category", None)
    ok = OutageKind(str(outage_kind).strip().lower())
    merged = dict(metadata or {})
    merged["outage_kind"] = ok.value
    if outage_event_id is not None:
        merged["outage_event_id"] = outage_event_id
    return CapacityObservation(
        capacity_id=capacity_id,
        asset_id=asset_id,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        category=CapacityCategory.OUTAGE,
        dimension_kind=dimension_kind,
        metadata=merged,
        **kwargs,
    )
