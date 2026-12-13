"""Fixed outright contractual pricing rules."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

__all__ = [
    "FixedPriceRule",
    "evaluate_fixed_price",
]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _exact_date(value: object, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact date")
    return value


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


@dataclass(frozen=True, slots=True)
class FixedPriceRule:
    """Agreed outright contractual price with optional half-open validity period."""

    price: Decimal
    currency: str
    price_unit: str
    valid_from: date | None = None
    valid_to: date | None = None
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "price", _decimal(self.price, "price"))
        object.__setattr__(self, "currency", _text(self.currency, "currency"))
        object.__setattr__(self, "price_unit", _text(self.price_unit, "price_unit"))
        if self.valid_from is not None:
            _exact_date(self.valid_from, "valid_from")
        if self.valid_to is not None:
            _exact_date(self.valid_to, "valid_to")
        if self.valid_from and self.valid_to and self.valid_from >= self.valid_to:
            raise ValueError("valid_to must follow valid_from")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


def evaluate_fixed_price(
    rule: FixedPriceRule,
    *,
    pricing_date: date | None = None,
) -> Decimal:
    """Return the contracted fixed price, checking optional half-open validity bounds."""
    if not isinstance(rule, FixedPriceRule):
        raise TypeError("rule must be a FixedPriceRule")
    if pricing_date is not None:
        d = _exact_date(pricing_date, "pricing_date")
        if rule.valid_from is not None and d < rule.valid_from:
            raise ValueError(f"pricing_date {d.isoformat()} precedes fixed price valid_from")
        if rule.valid_to is not None and d >= rule.valid_to:
            raise ValueError(f"pricing_date {d.isoformat()} is on or after fixed price valid_to")
    elif rule.valid_from is not None or rule.valid_to is not None:
        raise ValueError("pricing_date is required when FixedPriceRule has validity bounds")
    return rule.price
