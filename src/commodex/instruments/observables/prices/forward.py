"""Forward commodity price observations with delivery-period attribution."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ....core.calendar.types import DateRange, DeliveryPeriod
from ..enums import ObservationOrigin, ObservationStatus
from .enums import PriceSourceKind, PriceType
from .types import PriceObservation

__all__ = ("create_forward_price", "is_forward_price")


def create_forward_price(
    observable_reference: Any,
    *,
    amount: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    delivery_period: DeliveryPeriod | DateRange,
    observation_date: date | None = None,
    instant: datetime | None = None,
    published_at: datetime | None = None,
    status: ObservationStatus | str = ObservationStatus.FINAL,
    source_kind: PriceSourceKind | str = PriceSourceKind.MARKET_OBSERVED,
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED,
    **kwargs: Any,
) -> PriceObservation:
    """Create a forward delivery :class:`PriceObservation` with explicit delivery-period attribution."""
    if not isinstance(delivery_period, (DeliveryPeriod, DateRange)):
        raise TypeError("Forward price requires a Core Calendar DeliveryPeriod or DateRange")
    return PriceObservation(
        observable_reference=observable_reference,
        amount=amount,
        currency=currency,
        quotation_unit=quotation_unit,
        price_type=PriceType.FORWARD,
        delivery_period=delivery_period,
        observation_date=observation_date,
        instant=instant,
        published_at=published_at,
        status=status,
        source_kind=source_kind,
        origin=origin,
        **kwargs,
    )


def is_forward_price(obs: PriceObservation) -> bool:
    return obs.price_type is PriceType.FORWARD
