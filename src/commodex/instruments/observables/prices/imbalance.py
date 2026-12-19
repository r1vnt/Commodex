"""Power and gas imbalance settlement price observations (permitting negative cash-out prices)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ..enums import ObservationOrigin, ObservationStatus
from .enums import PriceSourceKind, PriceType
from .types import PriceObservation

__all__ = ("create_imbalance_price",)


def create_imbalance_price(
    observable_reference: Any,
    *,
    amount: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    imbalance_direction: str | None = None,
    observation_date: date | None = None,
    instant: datetime | None = None,
    observation_window: Any = None,
    published_at: datetime | None = None,
    status: ObservationStatus | str = ObservationStatus.FINAL,
    **kwargs: Any,
) -> PriceObservation:
    """Create an energy imbalance settlement :class:`PriceObservation` (permits negative imbalance prices)."""
    meta = dict(kwargs.pop("metadata", {}) or {})
    if imbalance_direction is not None:
        meta["imbalance_direction"] = str(imbalance_direction).strip().lower()
    return PriceObservation(
        observable_reference=observable_reference,
        amount=amount,
        currency=currency,
        quotation_unit=quotation_unit,
        price_type=PriceType.IMBALANCE,
        observation_date=observation_date,
        instant=instant,
        observation_window=observation_window,
        published_at=published_at,
        status=status,
        source_kind=PriceSourceKind.EXCHANGE_OFFICIAL,
        origin=ObservationOrigin.ASSESSED,
        metadata=meta,
        **kwargs,
    )
