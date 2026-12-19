"""Executed market transaction and last-traded price observations."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ..enums import ObservationOrigin, ObservationStatus
from .enums import PriceSourceKind, PriceType
from .types import PriceObservation

__all__ = ("create_last_traded_price", "create_transaction_price")


def create_last_traded_price(
    observable_reference: Any,
    *,
    amount: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    observation_date: date | None = None,
    instant: datetime | None = None,
    published_at: datetime | None = None,
    volume: Decimal | int | str | None = None,
    status: ObservationStatus | str = ObservationStatus.FINAL,
    **kwargs: Any,
) -> PriceObservation:
    """Create a last-traded transaction :class:`PriceObservation`."""
    meta = dict(kwargs.pop("metadata", {}) or {})
    if volume is not None:
        meta["transaction_volume"] = str(volume)
    return PriceObservation(
        observable_reference=observable_reference,
        amount=amount,
        currency=currency,
        quotation_unit=quotation_unit,
        price_type=PriceType.LAST_TRADED,
        observation_date=observation_date,
        instant=instant,
        published_at=published_at,
        status=status,
        source_kind=PriceSourceKind.MARKET_OBSERVED,
        origin=ObservationOrigin.OBSERVED,
        metadata=meta,
        **kwargs,
    )


create_transaction_price = create_last_traded_price
