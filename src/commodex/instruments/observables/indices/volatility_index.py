"""Volatility index observable constructors (Section 10.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .index_level import create_index_level
from .types import IndexCategory, IndexCurrencyTreatment, IndexObservation, IndexReturnType

__all__ = ("create_volatility_index_observation",)


def create_volatility_index_observation(
    index_id: str,
    *,
    methodology_version: str,
    reference_date: date,
    level: Decimal | int | str,
    horizon_days: int | None = None,
    quoting_convention: str = "percentage_points",
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> IndexObservation:
    """Create a volatility :class:`IndexObservation` for volatility-linked commodity instruments."""
    kwargs.pop("category", None)
    kwargs.pop("return_type", None)
    kwargs.setdefault("currency_treatment", IndexCurrencyTreatment.DIMENSIONLESS)
    merged_meta = dict(metadata or {})
    if horizon_days is not None:
        if isinstance(horizon_days, bool) or not isinstance(horizon_days, int) or horizon_days <= 0:
            raise ValueError("horizon_days must be a positive integer")
        merged_meta["horizon_days"] = horizon_days
    merged_meta["quoting_convention"] = quoting_convention
    return create_index_level(
        index_id,
        methodology_version=methodology_version,
        reference_date=reference_date,
        level=level,
        category=IndexCategory.VOLATILITY,
        return_type=IndexReturnType.VOLATILITY,
        metadata=merged_meta,
        **kwargs,
    )
