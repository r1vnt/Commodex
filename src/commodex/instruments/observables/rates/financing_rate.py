"""Commodity trade and deferred-payment financing rate observations (Section 12.1)."""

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

__all__ = ("create_financing_rate",)


def create_financing_rate(
    rate_id: str,
    *,
    reference_date: date,
    value: Decimal | int | str,
    currency: str,
    tenor: str,
    day_count_convention: DayCountConvention | str = "ACT/360",
    compounding: CompoundingConvention | str = CompoundingConvention.SIMPLE,
    publication_basis: RatePublicationBasis | str = RatePublicationBasis.BILATERAL_AGREED,
    quoting_unit: RateQuotingUnit | str = RateQuotingUnit.DECIMAL,
    reference_rate_id: str | None = None,
    margin_bps: Decimal | None = None,
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> RateObservation:
    """Create a commodity financing :class:`RateObservation` (optionally recording benchmark + margin)."""
    kwargs.pop("category", None)
    merged_meta = dict(metadata or {})
    if reference_rate_id is not None:
        merged_meta["reference_rate_id"] = reference_rate_id
    if margin_bps is not None:
        if isinstance(margin_bps, (bool, float)):
            raise TypeError("margin_bps must be a Decimal")
        merged_meta["margin_bps"] = str(margin_bps)
    return RateObservation(
        rate_id=rate_id,
        reference_date=reference_date,
        value=value,  # type: ignore[arg-type]
        currency=currency,
        tenor=tenor,
        day_count_convention=day_count_convention,
        compounding=compounding,
        publication_basis=publication_basis,
        category=RateCategory.FINANCING,
        quoting_unit=quoting_unit,
        metadata=merged_meta,
        **kwargs,
    )
