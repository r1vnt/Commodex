"""Percentage-strike forward-start option ``K = alpha * S_{T_0}`` (Section 16.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..enums import PayoffRight
from ..primitives.types import _exact_decimal
from ..vanilla.intrinsic import call_intrinsic_per_unit, put_intrinsic_per_unit
from .base import ForwardStartOptionPayoff, StrikeDeterminationRule

__all__ = (
    "evaluate_percentage_strike_option",
    "PercentageStrikeOptionPayoff",
)


def evaluate_percentage_strike_option(
    strike_fixing: Decimal,
    settlement_price: Decimal,
    *,
    alpha: Decimal = Decimal("1"),
    right: PayoffRight = PayoffRight.CALL,
    quantity: Decimal = Decimal("1"),
) -> Decimal:
    """Compute scalar forward-start payoff ``Q * max(S_T - alpha * S_{T_0}, 0)`` (or put)."""
    s0 = _exact_decimal(strike_fixing, "strike_fixing")
    st = _exact_decimal(settlement_price, "settlement_price")
    a = _exact_decimal(alpha, "alpha")
    q = _exact_decimal(quantity, "quantity")
    if a <= Decimal("0"):
        raise ValueError(f"alpha must be > 0 (got {a})")
    if q < Decimal("0"):
        raise ValueError(f"quantity must be >= 0 (got {q})")
    k = a * s0
    if right is PayoffRight.CALL:
        return q * call_intrinsic_per_unit(st, k)
    return q * put_intrinsic_per_unit(st, k)


@dataclass(frozen=True, kw_only=True)
class PercentageStrikeOptionPayoff(ForwardStartOptionPayoff):
    """Forward-start option with pure percentage strike ``K = alpha * S_{T_0}``."""

    strike_rule: StrikeDeterminationRule = StrikeDeterminationRule.MULTIPLICATIVE
    strike_spread: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        if self.strike_rule is not StrikeDeterminationRule.MULTIPLICATIVE:
            raise ValueError("PercentageStrikeOptionPayoff requires strike_rule=MULTIPLICATIVE")
        if _exact_decimal(self.strike_spread, "strike_spread") != Decimal("0"):
            raise ValueError("PercentageStrikeOptionPayoff requires strike_spread=0")
        super().__post_init__()
