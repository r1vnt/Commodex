"""Externally supplied forward interest-rate observations (Section 12.1 — curve derivation belongs in Curves)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ....core.conventions.day_count import DayCountConvention
from ..enums import ObservationOrigin, ObservationStatus
from .types import (
    CompoundingConvention,
    ForwardRateObservation,
    RatePublicationBasis,
    RateQuotingUnit,
)

__all__ = (
    "ForwardRateObservation",
    "create_forward_rate",
)


def create_forward_rate(
    forward_rate_id: str,
    *,
    valuation_date: date,
    accrual_start: date,
    accrual_end: date,
    value: Decimal | int | str,
    currency: str,
    tenor: str,
    day_count_convention: DayCountConvention | str = "ACT/360",
    compounding: CompoundingConvention | str = CompoundingConvention.SIMPLE,
    publication_basis: RatePublicationBasis | str = RatePublicationBasis.EXTERNALLY_SUPPLIED,
    quoting_unit: RateQuotingUnit | str = RateQuotingUnit.DECIMAL,
    curve_reference: str | None = None,
    provider_id: str | None = None,
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED,
    status: ObservationStatus | str = ObservationStatus.FINAL,
    published_at: datetime | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> ForwardRateObservation:
    """Create an externally supplied projected :class:`ForwardRateObservation` over ``[accrual_start, accrual_end]``."""
    return ForwardRateObservation(
        forward_rate_id=forward_rate_id,
        valuation_date=valuation_date,
        accrual_start=accrual_start,
        accrual_end=accrual_end,
        value=value,  # type: ignore[arg-type]
        currency=currency,
        tenor=tenor,
        day_count_convention=day_count_convention,
        compounding=compounding,
        publication_basis=publication_basis,
        quoting_unit=quoting_unit,
        curve_reference=curve_reference,
        provider_id=provider_id,
        origin=origin,
        status=status,
        published_at=published_at,
        metadata=metadata if metadata is not None else {},
    )
