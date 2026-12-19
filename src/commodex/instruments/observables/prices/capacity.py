"""Infrastructure capacity price observations (e.g. EUR/MW/month, pipeline entry/exit capacity)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ..enums import ObservationOrigin, ObservationStatus
from .enums import PriceSourceKind, PriceType
from .types import PriceObservation

__all__ = ("create_capacity_price",)


def create_capacity_price(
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
    source_kind: PriceSourceKind | str = PriceSourceKind.AUCTION_OFFICIAL,
    **kwargs: Any,
) -> PriceObservation:
    """Create a capacity reservation or utilisation :class:`PriceObservation`."""
    return PriceObservation(
        observable_reference=observable_reference,
        amount=amount,
        currency=currency,
        quotation_unit=quotation_unit,
        price_type=PriceType.CAPACITY,
        observation_date=observation_date,
        instant=instant,
        observation_window=observation_window,
        published_at=published_at,
        status=status,
        source_kind=source_kind,
        origin=ObservationOrigin.OBSERVED,
        **kwargs,
    )
