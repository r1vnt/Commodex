"""Balancing-market price observations for electricity and gas system balancing."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ..enums import ObservationOrigin, ObservationStatus
from .enums import PriceSourceKind, PriceType
from .types import PriceObservation

__all__ = ("create_balancing_price",)


def create_balancing_price(
    observable_reference: Any,
    *,
    amount: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    regulation_direction: str | None = None,
    observation_date: date | None = None,
    instant: datetime | None = None,
    observation_window: Any = None,
    published_at: datetime | None = None,
    status: ObservationStatus | str = ObservationStatus.FINAL,
    **kwargs: Any,
) -> PriceObservation:
    """Create a balancing-market :class:`PriceObservation` (permits negative balancing prices)."""
    meta = dict(kwargs.pop("metadata", {}) or {})
    if regulation_direction is not None:
        meta["regulation_direction"] = str(regulation_direction).strip().lower()
    return PriceObservation(
        observable_reference=observable_reference,
        amount=amount,
        currency=currency,
        quotation_unit=quotation_unit,
        price_type=PriceType.BALANCING,
        observation_date=observation_date,
        instant=instant,
        observation_window=observation_window,
        published_at=published_at,
        status=status,
        source_kind=PriceSourceKind.AUCTION_OFFICIAL,
        origin=ObservationOrigin.OBSERVED,
        metadata=meta,
        **kwargs,
    )
