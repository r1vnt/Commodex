"""Futures contract price observations supporting negative and minor-unit quotations."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ..enums import ObservationOrigin, ObservationStatus
from .enums import PriceSourceKind, PriceType
from .types import PriceObservation

__all__ = ("create_futures_price", "is_futures_price")


def create_futures_price(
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
    """Create a futures contract :class:`PriceObservation` (permits zero and negative prices)."""
    return PriceObservation(
        observable_reference=observable_reference,
        amount=amount,
        currency=currency,
        quotation_unit=quotation_unit,
        price_type=PriceType.FUTURES,
        observation_date=observation_date,
        instant=instant,
        published_at=published_at,
        status=status,
        source_kind=source_kind,
        origin=origin,
        **kwargs,
    )


def is_futures_price(obs: PriceObservation) -> bool:
    return obs.price_type is PriceType.FUTURES
