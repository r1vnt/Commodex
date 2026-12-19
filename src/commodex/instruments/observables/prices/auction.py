"""Auction clearing price observations (e.g. day-ahead power and allowance auctions)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ..enums import ObservationOrigin, ObservationStatus
from .enums import PriceSourceKind, PriceType
from .types import PriceObservation

__all__ = ("create_auction_clearing_price",)


def create_auction_clearing_price(
    observable_reference: Any,
    *,
    amount: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    observation_date: date | None = None,
    instant: datetime | None = None,
    observation_window: Any = None,
    published_at: datetime | None = None,
    status: ObservationStatus | str = ObservationStatus.FINAL,
    **kwargs: Any,
) -> PriceObservation:
    """Create an official auction clearing :class:`PriceObservation` (permits negative power clearing prices)."""
    return PriceObservation(
        observable_reference=observable_reference,
        amount=amount,
        currency=currency,
        quotation_unit=quotation_unit,
        price_type=PriceType.AUCTION_CLEARING,
        observation_date=observation_date,
        instant=instant,
        observation_window=observation_window,
        published_at=published_at,
        status=status,
        source_kind=PriceSourceKind.AUCTION_OFFICIAL,
        origin=ObservationOrigin.OBSERVED,
        **kwargs,
    )
