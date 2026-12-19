"""Best-of rainbow option payoff ``Q * max(max_i X_i - K, 0)`` (Section 14.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..spread.base import SpreadPayoffMode
from .base import BaseRainbowPayoff
from .maximum import compute_rainbow_maximum

__all__ = ("BestOfPayoff",)


@dataclass(frozen=True, kw_only=True)
class BestOfPayoff(BaseRainbowPayoff):
    """Best-of rainbow option on economically comparable ``X_i`` (call or put)."""

    mode: SpreadPayoffMode = SpreadPayoffMode.CALL

    def __post_init__(self) -> None:
        if self.mode is SpreadPayoffMode.LINEAR:
            raise ValueError("BestOfPayoff requires mode=CALL or mode=PUT (use MaximumRainbowPayoff for linear)")
        super().__post_init__()

    def compute_rainbow_statistic(
        self, comparable: tuple[tuple[str, Decimal], ...]
    ) -> tuple[Decimal, tuple[str, ...]]:
        winner_id, max_val = compute_rainbow_maximum(comparable)
        return max_val, (f"best_asset={winner_id}",)
