"""Basket put option payoff ``Pi = Q * max(K - B, 0)`` (Section 14.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Sequence

from ..primitives.types import _exact_decimal
from ..spread.base import SpreadPayoffMode
from ..vanilla.intrinsic import put_intrinsic_per_unit
from .arithmetic import ArithmeticBasketPayoff

__all__ = (
    "evaluate_basket_put",
    "BasketPutPayoff",
)


def evaluate_basket_put(
    prices: Sequence[Decimal],
    weights: Sequence[Decimal],
    strike: Decimal,
    quantity: Decimal = Decimal("1"),
    *,
    normalise_weights: bool = False,
) -> Decimal:
    """Compute scalar arithmetic basket put ``Q * max(K - sum(w_i * S_i), 0)``."""
    ps = [_exact_decimal(p, "price") for p in prices]
    ws = [_exact_decimal(w, "weight") for w in weights]
    if not ps or len(ps) != len(ws):
        raise ValueError("prices and weights must be non-empty sequences of equal length")
    k = _exact_decimal(strike, "strike")
    q = _exact_decimal(quantity, "quantity")
    if q < Decimal("0"):
        raise ValueError("quantity must be >= 0")
    level = sum((w * p for w, p in zip(ws, ps)), Decimal("0"))
    if normalise_weights:
        w_sum = sum(ws, Decimal("0"))
        if w_sum == Decimal("0"):
            raise ValueError("weight sum cannot be zero when normalise_weights=True")
        level = level / w_sum
    return q * put_intrinsic_per_unit(level, k)


@dataclass(frozen=True, kw_only=True)
class BasketPutPayoff(ArithmeticBasketPayoff):
    """Basket put option ``Pi = Q * max(K - B, 0)``."""

    mode: SpreadPayoffMode = SpreadPayoffMode.PUT

    def __post_init__(self) -> None:
        if self.mode is not SpreadPayoffMode.PUT:
            raise ValueError("BasketPutPayoff requires mode=SpreadPayoffMode.PUT")
        super().__post_init__()
