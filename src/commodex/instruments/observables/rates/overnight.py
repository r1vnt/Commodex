"""Overnight reference rate observations for financing and collateral (Section 12.1)."""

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

__all__ = ("create_overnight_rate",)


def create_overnight_rate(
    rate_id: str,
    *,
    reference_date: date,
    value: Decimal | int | str,
    currency: str,
    day_count_convention: DayCountConvention | str = "ACT/360",
    compounding: CompoundingConvention | str = CompoundingConvention.DAILY_COMPOUNDED,
    publication_basis: RatePublicationBasis | str = RatePublicationBasis.CENTRAL_BANK,
    quoting_unit: RateQuotingUnit | str = RateQuotingUnit.DECIMAL,
    tenor: str = "ON",
    **kwargs: Any,
) -> RateObservation:
    """Create an overnight reference :class:`RateObservation`."""
    kwargs.pop("category", None)
    return RateObservation(
        rate_id=rate_id,
        reference_date=reference_date,
        value=value,  # type: ignore[arg-type]
        currency=currency,
        tenor=tenor,
        day_count_convention=day_count_convention,
        compounding=compounding,
        publication_basis=publication_basis,
        category=RateCategory.OVERNIGHT,
        quoting_unit=quoting_unit,
        **kwargs,
    )
