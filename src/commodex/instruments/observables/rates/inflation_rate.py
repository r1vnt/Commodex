"""Inflation rate observations for commodity contract escalation (Section 12.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from ....core.conventions.day_count import DayCountConvention
from .types import (
    CompoundingConvention,
    RateCategory,
    RateObservation,
    RatePublicationBasis,
    RateQuotingUnit,
)

__all__ = ("create_inflation_rate",)


def create_inflation_rate(
    rate_id: str,
    *,
    reference_date: date,
    value: Decimal | int | str,
    currency: str,
    tenor: str = "1Y",
    day_count_convention: DayCountConvention | str = "ACT/ACT",
    compounding: CompoundingConvention | str = CompoundingConvention.ANNUAL,
    publication_basis: RatePublicationBasis | str = RatePublicationBasis.ADMINISTRATOR_PUBLISHED,
    quoting_unit: RateQuotingUnit | str = RateQuotingUnit.DECIMAL,
    reference_index_id: str | None = None,
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> RateObservation:
    """Create an inflation :class:`RateObservation` (YoY observed or breakeven escalation rate)."""
    kwargs.pop("category", None)
    merged_meta = dict(metadata or {})
    if reference_index_id is not None:
        merged_meta["reference_index_id"] = reference_index_id
    return RateObservation(
        rate_id=rate_id,
        reference_date=reference_date,
        value=value,  # type: ignore[arg-type]
        currency=currency,
        tenor=tenor,
        day_count_convention=day_count_convention,
        compounding=compounding,
        publication_basis=publication_basis,
        category=RateCategory.INFLATION,
        quoting_unit=quoting_unit,
        metadata=merged_meta,
        **kwargs,
    )
