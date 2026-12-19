"""Defined market opening price observations."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ..enums import ObservationOrigin, ObservationStatus
from .enums import PriceSourceKind, PriceType
from .types import PriceObservation

__all__ = ("create_opening_price",)


def create_opening_price(
    observable_reference: Any,
    *,
    amount: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    observation_date: date | None = None,
    instant: datetime | None = None,
    published_at: datetime | None = None,
    status: ObservationStatus | str = ObservationStatus.FINAL,
    source_kind: PriceSourceKind | str = PriceSourceKind.EXCHANGE_OFFICIAL,
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED,
    **kwargs: Any,
) -> PriceObservation:
    """Create a defined opening :class:`PriceObservation`."""
    return PriceObservation(
        observable_reference=observable_reference,
        amount=amount,
        currency=currency,
        quotation_unit=quotation_unit,
        price_type=PriceType.OPENING,
        observation_date=observation_date,
        instant=instant,
        published_at=published_at,
        status=status,
        source_kind=source_kind,
        origin=origin,
        **kwargs,
    )
