"""Quoted option premium price observations."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ..enums import ObservationOrigin, ObservationStatus
from .enums import PriceSourceKind, PriceType
from .negative_prices import DEFAULT_OPTION_PREMIUM_BOUNDS, validate_price_observation_bounds
from .types import PriceObservation

__all__ = ("create_option_premium_price", "is_option_premium_price")


def create_option_premium_price(
    observable_reference: Any,
    *,
    amount: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    observation_date: date | None = None,
    instant: datetime | None = None,
    published_at: datetime | None = None,
    status: ObservationStatus | str = ObservationStatus.FINAL,
    source_kind: PriceSourceKind | str = PriceSourceKind.MARKET_OBSERVED,
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED,
    allow_negative: bool = False,
    **kwargs: Any,
) -> PriceObservation:
    """Create an option premium :class:`PriceObservation` (enforces non-negative premium unless overridden)."""
    obs = PriceObservation(
        observable_reference=observable_reference,
        amount=amount,
        currency=currency,
        quotation_unit=quotation_unit,
        price_type=PriceType.OPTION_PREMIUM,
        observation_date=observation_date,
        instant=instant,
        published_at=published_at,
        status=status,
        source_kind=source_kind,
        origin=origin,
        **kwargs,
    )
    if not allow_negative:
        validate_price_observation_bounds(obs, DEFAULT_OPTION_PREMIUM_BOUNDS)
    return obs


def is_option_premium_price(obs: PriceObservation) -> bool:
    return obs.price_type is PriceType.OPTION_PREMIUM
