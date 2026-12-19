"""Externally supplied discount factor observations (Section 12.1 — curve calibration belongs in Curves)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ....core.conventions.day_count import DayCountConvention
from ..enums import ObservationOrigin, ObservationStatus
from .types import DiscountFactorObservation, RatePublicationBasis

__all__ = (
    "DiscountFactorObservation",
    "create_discount_factor",
)


def create_discount_factor(
    discount_factor_id: str,
    *,
    valuation_date: date,
    maturity_date: date,
    value: Decimal | int | str,
    currency: str,
    day_count_convention: DayCountConvention | str = "ACT/365F",
    publication_basis: RatePublicationBasis | str = RatePublicationBasis.EXTERNALLY_SUPPLIED,
    curve_reference: str | None = None,
    provider_id: str | None = None,
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED,
    status: ObservationStatus | str = ObservationStatus.FINAL,
    published_at: datetime | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> DiscountFactorObservation:
    """Create an externally supplied :class:`DiscountFactorObservation` pricing input."""
    return DiscountFactorObservation(
        discount_factor_id=discount_factor_id,
        valuation_date=valuation_date,
        maturity_date=maturity_date,
        value=value,  # type: ignore[arg-type]
        currency=currency,
        day_count_convention=day_count_convention,
        publication_basis=publication_basis,
        curve_reference=curve_reference,
        provider_id=provider_id,
        origin=origin,
        status=status,
        published_at=published_at,
        metadata=metadata if metadata is not None else {},
    )
