"""Commodity repo financing rate observations (Section 12.1)."""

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

__all__ = ("create_repo_rate",)


def create_repo_rate(
    rate_id: str,
    *,
    reference_date: date,
    value: Decimal | int | str,
    currency: str,
    tenor: str,
    day_count_convention: DayCountConvention | str = "ACT/360",
    compounding: CompoundingConvention | str = CompoundingConvention.SIMPLE,
    publication_basis: RatePublicationBasis | str = RatePublicationBasis.MARKET_QUOTED,
    quoting_unit: RateQuotingUnit | str = RateQuotingUnit.DECIMAL,
    collateral_commodity: str | None = None,
    haircut_reference: str | None = None,
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> RateObservation:
    """Create a commodity repo financing :class:`RateObservation`."""
    kwargs.pop("category", None)
    merged_meta = dict(metadata or {})
    if haircut_reference is not None:
        merged_meta["haircut_reference"] = haircut_reference
    return RateObservation(
        rate_id=rate_id,
        reference_date=reference_date,
        value=value,  # type: ignore[arg-type]
        currency=currency,
        tenor=tenor,
        day_count_convention=day_count_convention,
        compounding=compounding,
        publication_basis=publication_basis,
        category=RateCategory.REPO,
        quoting_unit=quoting_unit,
        commodity=collateral_commodity,
        metadata=merged_meta,
        **kwargs,
    )
