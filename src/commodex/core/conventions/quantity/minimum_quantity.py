"""Minimum trade quantity and permitted trading quantity increment rules."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

__all__ = [
    "MinimumQuantityRule",
    "validate_trade_quantity",
]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _decimal(
    value: object,
    name: str,
    *,
    allow_negative: bool = False,
    allow_zero: bool = False,
) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if not allow_negative and result < 0:
        raise ValueError(f"{name} cannot be negative")
    if not allow_zero and result == 0:
        raise ValueError(f"{name} must be strictly positive")
    return result


@dataclass(frozen=True, slots=True)
class MinimumQuantityRule:
    """Minimum order/trade size, maximum order size, and permitted trading increment."""

    minimum_trade_quantity: Decimal
    quantity_unit: str
    quantity_increment: Decimal | None = None
    maximum_trade_quantity: Decimal | None = None
    description: str = ""

    def __post_init__(self) -> None:
        min_q = _decimal(self.minimum_trade_quantity, "minimum_trade_quantity")
        object.__setattr__(self, "minimum_trade_quantity", min_q)
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        if self.quantity_increment is not None:
            inc = _decimal(self.quantity_increment, "quantity_increment")
            object.__setattr__(self, "quantity_increment", inc)
        if self.maximum_trade_quantity is not None:
            max_q = _decimal(self.maximum_trade_quantity, "maximum_trade_quantity")
            if max_q < min_q:
                raise ValueError("maximum_trade_quantity cannot be less than minimum_trade_quantity")
            object.__setattr__(self, "maximum_trade_quantity", max_q)
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")

    def is_valid_increment(self, quantity: Decimal | int) -> bool:
        """Return ``True`` if ``quantity`` conforms to ``quantity_increment`` above minimum."""
        q = _decimal(quantity, "quantity")
        if self.quantity_increment is None:
            return True
        return Fraction(q - self.minimum_trade_quantity) % Fraction(self.quantity_increment) == 0


def validate_trade_quantity(
    quantity: Decimal | int,
    rule: MinimumQuantityRule,
) -> None:
    """Validate that ``quantity`` satisfies minimum, maximum, and increment constraints."""
    if not isinstance(rule, MinimumQuantityRule):
        raise TypeError("rule must be a MinimumQuantityRule")
    q = _decimal(quantity, "quantity")
    if q < rule.minimum_trade_quantity:
        raise ValueError(
            f"Quantity {q} {rule.quantity_unit} is below minimum_trade_quantity "
            f"{rule.minimum_trade_quantity}"
        )
    if rule.maximum_trade_quantity is not None and q > rule.maximum_trade_quantity:
        raise ValueError(
            f"Quantity {q} {rule.quantity_unit} exceeds maximum_trade_quantity "
            f"{rule.maximum_trade_quantity}"
        )
    if not rule.is_valid_increment(q):
        raise ValueError(
            f"Quantity {q} {rule.quantity_unit} does not align with quantity_increment "
            f"{rule.quantity_increment}"
        )
