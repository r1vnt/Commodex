"""Worst-of rainbow option payoff ``Q * max(min_i X_i - K, 0)`` (Section 14.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..spread.base import SpreadPayoffMode
from .base import BaseRainbowPayoff
from .minimum import compute_rainbow_minimum

__all__ = ("WorstOfPayoff",)


@dataclass(frozen=True, kw_only=True)
class WorstOfPayoff(BaseRainbowPayoff):
    """Worst-of rainbow option on economically comparable ``X_i`` (call or put)."""

    mode: SpreadPayoffMode = SpreadPayoffMode.CALL

    def __post_init__(self) -> None:
        if self.mode is SpreadPayoffMode.LINEAR:
            raise ValueError("WorstOfPayoff requires mode=CALL or mode=PUT (use MinimumRainbowPayoff for linear)")
        super().__post_init__()

    def compute_rainbow_statistic(
        self, comparable: tuple[tuple[str, Decimal], ...]
    ) -> tuple[Decimal, tuple[str, ...]]:
        worst_id, min_val = compute_rainbow_minimum(comparable)
        return min_val, (f"worst_asset={worst_id}",)
