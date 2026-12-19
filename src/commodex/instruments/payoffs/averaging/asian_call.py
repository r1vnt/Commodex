"""Specialised Asian Call payoff (fixed-strike average-price and floating-strike average-strike) (Section 9.2)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..enums import PayoffRight
from ...observables.aggregation.types import AggregationInput
from ...observables.fixings.fixing_series import FixingSeries
from ..primitives.types import DimensionalValue, _exact_decimal
from ..types import PayoffResult
from .average_price import AveragePricePayoff
from .average_strike import AverageStrikePayoff
from .base import AveragingMethod

__all__ = (
    "AsianCallPayoff",
    "AsianAverageStrikeCallPayoff",
    "evaluate_asian_call_payoff",
)


@dataclass(frozen=True, kw_only=True)
class AsianCallPayoff(AveragePricePayoff):
    """Fixed-strike Asian call option ``Q * max(A - K, 0)``."""

    right: PayoffRight = PayoffRight.CALL

    def __post_init__(self) -> None:
        object.__setattr__(self, "right", PayoffRight.CALL)
        super().__post_init__()


@dataclass(frozen=True, kw_only=True)
class AsianAverageStrikeCallPayoff(AverageStrikePayoff):
    """Floating-strike Asian call option ``Q * max(S_T - A, 0)``."""

    right: PayoffRight = PayoffRight.CALL

    def __post_init__(self) -> None:
        object.__setattr__(self, "right", PayoffRight.CALL)
        super().__post_init__()


def evaluate_asian_call_payoff(
    *,
    observations: FixingSeries | Sequence[AggregationInput | DimensionalValue | Decimal | int | str],
    strike_price: Decimal | int | str,
    quantity: Decimal | int | str,
    currency: str,
    averaging_method: AveragingMethod = AveragingMethod.ARITHMETIC,
    payoff_id: str = "asian_call",
    **kwargs: Any,
) -> PayoffResult:
    """Convenience helper evaluating fixed-strike Asian call ``Q * max(A - K, 0)``."""
    opt = AsianCallPayoff(
        payoff_id=payoff_id,
        series_key="series",
        strike_price=_exact_decimal(strike_price, "strike_price"),
        quantity=_exact_decimal(quantity, "quantity"),
        currency=currency,
        averaging_method=averaging_method,
        **kwargs,
    )
    return opt.evaluate({"series": observations})
