"""Exact-decimal commercial quantity rounding rules."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import cast

from ..enums import RoundingMode
from ..settlement.rounding import round_decimal

__all__ = [
    "QuantityRoundingRule",
    "round_quantity",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if result <= 0:
        raise ValueError(f"{name} must be strictly positive")
    return result


@dataclass(frozen=True, slots=True)
class QuantityRoundingRule:
    """Contractual rounding precision for physical or contract quantities."""

    mode: RoundingMode | str = RoundingMode.HALF_UP
    decimal_places: int | None = None
    increment: Decimal | None = None
    quantity_unit: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "mode", RoundingMode(self.mode))
        if (self.decimal_places is None) == (self.increment is None):
            raise ValueError("QuantityRoundingRule requires exactly one of decimal_places or increment")
        if self.decimal_places is not None:
            if (
                isinstance(self.decimal_places, bool)
                or not isinstance(self.decimal_places, int)
                or self.decimal_places < 0
            ):
                raise ValueError("decimal_places must be a non-negative integer")
        if self.increment is not None:
            object.__setattr__(self, "increment", _decimal(self.increment, "increment"))
        object.__setattr__(self, "quantity_unit", _opt_text(self.quantity_unit, "quantity_unit"))


def round_quantity(
    quantity: Decimal | int,
    rule: QuantityRoundingRule,
) -> Decimal:
    """Round ``quantity`` using exact :class:`Decimal` arithmetic per ``rule``."""
    if not isinstance(rule, QuantityRoundingRule):
        raise TypeError("rule must be a QuantityRoundingRule")
    return round_decimal(
        quantity,
        mode=cast(RoundingMode, rule.mode),
        decimal_places=rule.decimal_places,
        increment=rule.increment,
    )
