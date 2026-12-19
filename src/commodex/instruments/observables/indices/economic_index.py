"""Macroeconomic escalation index observable constructors (Section 10.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .index_level import create_index_level
from .types import IndexCategory, IndexCurrencyTreatment, IndexObservation, IndexReturnType

__all__ = ("create_economic_index_observation",)


def create_economic_index_observation(
    index_id: str,
    *,
    methodology_version: str,
    reference_date: date,
    level: Decimal | int | str,
    region: str | None = None,
    seasonal_adjustment: str | None = None,
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> IndexObservation:
    """Create an economic reference :class:`IndexObservation` for contractual escalation."""
    kwargs.pop("category", None)
    kwargs.setdefault("currency_treatment", IndexCurrencyTreatment.DIMENSIONLESS)
    merged_meta = dict(metadata or {})
    if seasonal_adjustment is not None:
        merged_meta["seasonal_adjustment"] = seasonal_adjustment
    return create_index_level(
        index_id,
        methodology_version=methodology_version,
        reference_date=reference_date,
        level=level,
        category=IndexCategory.ECONOMIC,
        return_type=IndexReturnType.LEVEL,
        region=region,
        metadata=merged_meta,
        **kwargs,
    )
