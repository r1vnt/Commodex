"""Margrabe cash-equivalent exchange option ``Pi = Q * max(a * S_1 - b * S_2, 0)`` (Section 14.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..primitives.types import _exact_decimal
from .base import ExchangeApplication, ExchangePayoff, ExchangeSettlementMode

__all__ = (
    "evaluate_margrabe_exchange",
    "MargrabeExchangePayoff",
)


def evaluate_margrabe_exchange(
    price_1: Decimal,
    price_2: Decimal,
    *,
    ratio_1: Decimal = Decimal("1"),
    ratio_2: Decimal = Decimal("1"),
    quantity: Decimal = Decimal("1"),
    cash_adjustment: Decimal = Decimal("0"),
) -> Decimal:
    """Compute scalar cash-equivalent Margrabe exchange ``Q * max(a * S_1 - b * S_2 - C_adj, 0)``."""
    s1 = _exact_decimal(price_1, "price_1")
    s2 = _exact_decimal(price_2, "price_2")
    a = _exact_decimal(ratio_1, "ratio_1")
    b = _exact_decimal(ratio_2, "ratio_2")
    q = _exact_decimal(quantity, "quantity")
    c = _exact_decimal(cash_adjustment, "cash_adjustment")
    if a <= Decimal("0") or b <= Decimal("0"):
        raise ValueError("Exchange ratios ratio_1 and ratio_2 must be > 0")
    if q < Decimal("0"):
        raise ValueError("quantity must be >= 0")
    spread = a * s1 - b * s2 - c
    return q * (spread if spread > Decimal("0") else Decimal("0"))


@dataclass(frozen=True, kw_only=True)
class MargrabeExchangePayoff(ExchangePayoff):
    """Margrabe option to exchange ``b`` units of asset 2 for ``a`` units of asset 1."""

    application: ExchangeApplication = ExchangeApplication.MARGRABE
    settlement_mode: ExchangeSettlementMode = ExchangeSettlementMode.CASH_EQUIVALENT
