"""Price direction and sign interpretation rules for market quotations."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal, cast

from .enums import PriceDirection

__all__ = ["PriceDirectionRule"]


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


@dataclass(frozen=True, slots=True)
class PriceDirectionRule:
    """Defines how numeric sign and quote movements map to economic price direction."""

    direction: PriceDirection | str = PriceDirection.STANDARD
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "direction", PriceDirection(self.direction))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")

    @property
    def higher_quote_means_higher_value(self) -> bool:
        return cast(PriceDirection, self.direction) is not PriceDirection.INVERSE

    @property
    def economic_sign(self) -> Literal[1, -1]:
        """Return ``+1`` for standard/premium/spread quotes and ``-1`` for inverse quotes."""
        return -1 if cast(PriceDirection, self.direction) is PriceDirection.INVERSE else 1

    def economic_move_sign(
        self, old_quote: Decimal | int, new_quote: Decimal | int
    ) -> Literal[-1, 0, 1]:
        """Return ``+1`` if economic value increased, ``-1`` if decreased, ``0`` if unchanged."""
        delta = _decimal(new_quote, "new_quote") - _decimal(old_quote, "old_quote")
        if delta == 0:
            return 0
        raw_sign = 1 if delta > 0 else -1
        return cast(Literal[-1, 0, 1], raw_sign * self.economic_sign)

    def classify_differential(self, quoted_value: Decimal | int) -> str:
        """Classify a premium/discount quote as ``'premium'``, ``'discount'``, or ``'flat'``."""
        if cast(PriceDirection, self.direction) is not PriceDirection.PREMIUM_DISCOUNT:
            raise ValueError("classify_differential requires direction='premium_discount'")
        val = _decimal(quoted_value, "quoted_value")
        if val > 0:
            return "premium"
        if val < 0:
            return "discount"
        return "flat"
