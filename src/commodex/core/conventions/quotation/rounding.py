"""Exact-decimal quotation rounding for tick-size alignment and display precision."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import cast

from ..enums import RoundingMode
from ..settlement.rounding import round_decimal, round_to_tick

__all__ = [
    "QuotationRoundingRule",
    "round_quote_price",
    "round_to_display_precision",
]


def _decimal(
    value: object,
    name: str,
    *,
    allow_negative: bool = True,
    allow_zero: bool = True,
) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if not allow_negative and result < 0:
        raise ValueError(f"{name} cannot be negative")
    if not allow_zero and result == 0:
        raise ValueError(f"{name} must be non-zero")
    return result


@dataclass(frozen=True, slots=True)
class QuotationRoundingRule:
    """Rounding rule for aligning market quotations to tick size or display precision."""

    mode: RoundingMode | str = RoundingMode.HALF_UP
    tick_size: Decimal | None = None
    display_precision: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "mode", RoundingMode(self.mode))
        if self.tick_size is not None:
            object.__setattr__(
                self,
                "tick_size",
                _decimal(self.tick_size, "tick_size", allow_negative=False, allow_zero=False),
            )
        if self.display_precision is not None:
            if (
                isinstance(self.display_precision, bool)
                or not isinstance(self.display_precision, int)
                or self.display_precision < 0
            ):
                raise ValueError("display_precision must be a non-negative integer")
        if self.tick_size is None and self.display_precision is None:
            raise ValueError("QuotationRoundingRule requires tick_size, display_precision, or both")


def round_quote_price(
    price: Decimal | int,
    rule: QuotationRoundingRule,
) -> Decimal:
    """Round ``price`` using ``rule`` (tick-size alignment first when both tick and precision exist)."""
    if not isinstance(rule, QuotationRoundingRule):
        raise TypeError("rule must be a QuotationRoundingRule")
    val = _decimal(price, "price")
    mode = cast(RoundingMode, rule.mode)
    if rule.tick_size is not None:
        val = round_to_tick(val, rule.tick_size, mode=mode)
    if rule.display_precision is not None:
        val = round_decimal(val, mode=mode, decimal_places=rule.display_precision)
    return val


def round_to_display_precision(
    price: Decimal | int,
    display_precision: int,
    *,
    mode: RoundingMode | str = RoundingMode.HALF_UP,
) -> Decimal:
    """Round a quoted price to exact ``display_precision`` decimal places."""
    return round_decimal(price, mode=mode, decimal_places=display_precision)
