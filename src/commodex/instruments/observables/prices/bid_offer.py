"""Bid, ask, and two-sided bid/offer market quotations."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ..enums import ObservationOrigin, ObservationStatus
from .enums import PriceSourceKind, PriceType
from .types import BidOfferObservation, PriceObservation

__all__ = (
    "BidOfferObservation",
    "create_bid_price",
    "create_ask_price",
    "create_bid_offer",
)


def create_bid_price(
    observable_reference: Any,
    *,
    amount: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    observation_date: date | None = None,
    instant: datetime | None = None,
    published_at: datetime | None = None,
    status: ObservationStatus | str = ObservationStatus.FINAL,
    **kwargs: Any,
) -> PriceObservation:
    """Create a purchasing bid :class:`PriceObservation`."""
    return PriceObservation(
        observable_reference=observable_reference,
        amount=amount,
        currency=currency,
        quotation_unit=quotation_unit,
        price_type=PriceType.BID,
        observation_date=observation_date,
        instant=instant,
        published_at=published_at,
        status=status,
        source_kind=PriceSourceKind.MARKET_OBSERVED,
        origin=ObservationOrigin.OBSERVED,
        **kwargs,
    )


def create_ask_price(
    observable_reference: Any,
    *,
    amount: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    observation_date: date | None = None,
    instant: datetime | None = None,
    published_at: datetime | None = None,
    status: ObservationStatus | str = ObservationStatus.FINAL,
    **kwargs: Any,
) -> PriceObservation:
    """Create a selling ask/offer :class:`PriceObservation`."""
    return PriceObservation(
        observable_reference=observable_reference,
        amount=amount,
        currency=currency,
        quotation_unit=quotation_unit,
        price_type=PriceType.ASK,
        observation_date=observation_date,
        instant=instant,
        published_at=published_at,
        status=status,
        source_kind=PriceSourceKind.MARKET_OBSERVED,
        origin=ObservationOrigin.OBSERVED,
        **kwargs,
    )


def create_bid_offer(
    observable_reference: Any,
    *,
    bid: Decimal | int | str,
    ask: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    **kwargs: Any,
) -> BidOfferObservation:
    """Create a validated two-sided :class:`BidOfferObservation`."""
    return BidOfferObservation(
        observable_reference=observable_reference,
        bid=bid,  # type: ignore[arg-type]
        ask=ask,  # type: ignore[arg-type]
        currency=currency,
        quotation_unit=quotation_unit,
        **kwargs,
    )
