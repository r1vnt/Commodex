"""Underlying position creation payoff result component (e.g. futures option exercise) (Section 33.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..linear.base import _normalize_ccy
from ..primitives.types import _exact_decimal
from ..settlement.types import PositionDirection
from .types import PayoffComponentResult, ResultCategory

__all__ = ("PositionResultComponent",)


@dataclass(frozen=True, kw_only=True)
class PositionResultComponent(PayoffComponentResult):
    """Position-creation result component (e.g. long 10 crude futures at contractual entry price 75)."""

    category: ResultCategory = ResultCategory.POSITION
    underlying_reference: str
    direction: PositionDirection
    quantity: Decimal
    contractual_entry_price: Decimal
    price_currency: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "category", ResultCategory.POSITION)
        object.__setattr__(self, "underlying_reference", _text(self.underlying_reference, "underlying_reference"))
        d = (
            self.direction
            if isinstance(self.direction, PositionDirection)
            else PositionDirection(str(self.direction))
        )
        object.__setattr__(self, "direction", d)
        q = _exact_decimal(self.quantity, "quantity")
        if q <= Decimal("0"):
            raise ValueError(f"PositionResultComponent.quantity must be > 0 (got {q})")
        object.__setattr__(self, "quantity", q)
        object.__setattr__(
            self, "contractual_entry_price", _exact_decimal(self.contractual_entry_price, "contractual_entry_price")
        )
        if self.price_currency is not None:
            object.__setattr__(self, "price_currency", _normalize_ccy(self.price_currency, "price_currency"))
        super().__post_init__()
