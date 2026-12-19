"""Specialised Asian Put payoff (fixed-strike average-price and floating-strike average-strike) (Section 9.2)."""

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
    "AsianPutPayoff",
    "AsianAverageStrikePutPayoff",
    "evaluate_asian_put_payoff",
)


@dataclass(frozen=True, kw_only=True)
class AsianPutPayoff(AveragePricePayoff):
    """Fixed-strike Asian put option ``Q * max(K - A, 0)``."""

    right: PayoffRight = PayoffRight.PUT

    def __post_init__(self) -> None:
        object.__setattr__(self, "right", PayoffRight.PUT)
        super().__post_init__()


@dataclass(frozen=True, kw_only=True)
class AsianAverageStrikePutPayoff(AverageStrikePayoff):
    """Floating-strike Asian put option ``Q * max(A - S_T, 0)``."""

    right: PayoffRight = PayoffRight.PUT

    def __post_init__(self) -> None:
        object.__setattr__(self, "right", PayoffRight.PUT)
        super().__post_init__()


def evaluate_asian_put_payoff(
    *,
    observations: FixingSeries | Sequence[AggregationInput | DimensionalValue | Decimal | int | str],
    strike_price: Decimal | int | str,
    quantity: Decimal | int | str,
    currency: str,
    averaging_method: AveragingMethod = AveragingMethod.ARITHMETIC,
    payoff_id: str = "asian_put",
    **kwargs: Any,
) -> PayoffResult:
    """Convenience helper evaluating fixed-strike Asian put ``Q * max(K - A, 0)``."""
    opt = AsianPutPayoff(
        payoff_id=payoff_id,
        series_key="series",
        strike_price=_exact_decimal(strike_price, "strike_price"),
        quantity=_exact_decimal(quantity, "quantity"),
        currency=currency,
        averaging_method=averaging_method,
        **kwargs,
    )
    return opt.evaluate({"series": observations})
