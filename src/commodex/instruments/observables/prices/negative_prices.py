"""Negative and zero commodity price policies integrated with Core Quotation Conventions (Section 7.4)."""

from __future__ import annotations

from decimal import Decimal

from ....core.conventions.quotation.enums import NegativePricePolicy
from ....core.conventions.quotation.negative_prices import (
    PriceBounds,
    allows_negative_prices,
    validate_price_bounds,
)
from .types import PriceObservation

__all__ = (
    "NegativePricePolicy",
    "PriceBounds",
    "allows_negative_prices",
    "validate_price_bounds",
    "DEFAULT_POWER_BOUNDS",
    "DEFAULT_FUTURES_BOUNDS",
    "DEFAULT_DIFFERENTIAL_BOUNDS",
    "DEFAULT_OPTION_PREMIUM_BOUNDS",
    "is_negative_price",
    "is_zero_price",
    "validate_price_observation_bounds",
)

DEFAULT_POWER_BOUNDS = PriceBounds(
    policy=NegativePricePolicy.ALLOWED,
    allow_zero=True,
    reason="Power spot, auction, balancing, and imbalance markets permit negative prices",
)

DEFAULT_FUTURES_BOUNDS = PriceBounds(
    policy=NegativePricePolicy.ALLOWED,
    allow_zero=True,
    reason="Commodity futures (e.g., WTI crude) may settle at zero or negative prices",
)

DEFAULT_DIFFERENTIAL_BOUNDS = PriceBounds(
    policy=NegativePricePolicy.ALLOWED,
    allow_zero=True,
    reason="Location, quality, and timing differentials may be positive, zero, or negative",
)

DEFAULT_OPTION_PREMIUM_BOUNDS = PriceBounds(
    policy=NegativePricePolicy.ZERO_FLOOR,
    allow_zero=True,
    reason="Standard option premiums are non-negative",
)


def is_negative_price(obs: PriceObservation) -> bool:
    """Return ``True`` if ``obs`` carries a strictly negative price amount."""
    return obs.amount is not None and obs.amount < Decimal("0")


def is_zero_price(obs: PriceObservation) -> bool:
    """Return ``True`` if ``obs`` carries an exact zero price amount."""
    return obs.amount is not None and obs.amount == Decimal("0")


def validate_price_observation_bounds(obs: PriceObservation, bounds: PriceBounds) -> None:
    """Validate a :class:`PriceObservation`'s amount against Core :class:`PriceBounds`."""
    if not isinstance(obs, PriceObservation):
        raise TypeError("obs must be a PriceObservation")
    if obs.amount is None:
        return
    validate_price_bounds(obs.amount, bounds)
