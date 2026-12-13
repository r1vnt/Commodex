"""Negative price policies and contractual price bounds for commodity quotations."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import cast

from .enums import NegativePricePolicy

__all__ = [
    "PriceBounds",
    "allows_negative_prices",
    "validate_price_bounds",
]


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


@dataclass(frozen=True, slots=True)
class PriceBounds:
    """Contractual minimum/maximum price bounds and negative-price policy."""

    policy: NegativePricePolicy | str = NegativePricePolicy.PROHIBITED
    min_price: Decimal | None = None
    max_price: Decimal | None = None
    allow_zero: bool = True
    reason: str = ""

    def __post_init__(self) -> None:
        policy = NegativePricePolicy(self.policy)
        object.__setattr__(self, "policy", policy)
        if type(self.allow_zero) is not bool:
            raise TypeError("allow_zero must be a bool")
        if not isinstance(self.reason, str):
            raise TypeError("reason must be a string")

        min_p = _decimal(self.min_price, "min_price") if self.min_price is not None else None
        max_p = _decimal(self.max_price, "max_price") if self.max_price is not None else None

        if min_p is not None and max_p is not None and min_p > max_p:
            raise ValueError("min_price cannot exceed max_price")

        if policy is NegativePricePolicy.PROHIBITED:
            if min_p is not None and min_p < 0:
                raise ValueError("PROHIBITED negative-price policy cannot have negative min_price")
            if max_p is not None and max_p < 0:
                raise ValueError("PROHIBITED negative-price policy cannot have negative max_price")
        elif policy is NegativePricePolicy.ZERO_FLOOR:
            if not self.allow_zero:
                raise ValueError("ZERO_FLOOR policy requires allow_zero=True")
            if min_p is None:
                min_p = Decimal(0)
            elif min_p < 0:
                raise ValueError("ZERO_FLOOR policy cannot have negative min_price")
        elif policy is NegativePricePolicy.BOUNDED:
            if min_p is None and max_p is None:
                raise ValueError("BOUNDED policy requires min_price, max_price, or both")

        object.__setattr__(self, "min_price", min_p)
        object.__setattr__(self, "max_price", max_p)


def allows_negative_prices(bounds: PriceBounds) -> bool:
    """Return ``True`` when negative quoted prices are permitted under ``bounds``."""
    if not isinstance(bounds, PriceBounds):
        raise TypeError("bounds must be a PriceBounds")
    policy = cast(NegativePricePolicy, bounds.policy)
    if policy in {NegativePricePolicy.PROHIBITED, NegativePricePolicy.ZERO_FLOOR}:
        return False
    if bounds.min_price is not None and bounds.min_price >= 0:
        return False
    return True


def validate_price_bounds(price: Decimal | int, bounds: PriceBounds) -> None:
    """Validate ``price`` against ``bounds``, raising ``ValueError`` on violation."""
    if not isinstance(bounds, PriceBounds):
        raise TypeError("bounds must be a PriceBounds")
    val = _decimal(price, "price")
    policy = cast(NegativePricePolicy, bounds.policy)

    if val < 0 and policy in {NegativePricePolicy.PROHIBITED, NegativePricePolicy.ZERO_FLOOR}:
        raise ValueError(
            f"Negative price {val} is not permitted under policy {policy.value!r}"
        )
    if val == 0 and not bounds.allow_zero:
        raise ValueError("Zero price is not permitted under this quotation convention")
    if bounds.min_price is not None and val < bounds.min_price:
        raise ValueError(f"Price {val} is below minimum bound {bounds.min_price}")
    if bounds.max_price is not None and val > bounds.max_price:
        raise ValueError(f"Price {val} exceeds maximum bound {bounds.max_price}")
