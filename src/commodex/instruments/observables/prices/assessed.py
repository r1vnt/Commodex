"""Externally assessed benchmark price observations with methodology attribution."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ..enums import ObservationOrigin, ObservationStatus
from .enums import PriceSourceKind, PriceType
from .types import PriceObservation

__all__ = ("create_assessed_price",)


def create_assessed_price(
    observable_reference: Any,
    *,
    amount: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    methodology_reference: str,
    observation_date: date,
    published_at: datetime | None = None,
    status: ObservationStatus | str = ObservationStatus.FINAL,
    **kwargs: Any,
) -> PriceObservation:
    """Create an externally assessed benchmark :class:`PriceObservation` with explicit methodology reference."""
    return PriceObservation(
        observable_reference=observable_reference,
        amount=amount,
        currency=currency,
        quotation_unit=quotation_unit,
        price_type=PriceType.ASSESSMENT,
        observation_date=observation_date,
        published_at=published_at,
        status=status,
        source_kind=PriceSourceKind.EXTERNAL_ASSESSMENT,
        origin=ObservationOrigin.ASSESSED,
        methodology_reference=methodology_reference,
        **kwargs,
    )
