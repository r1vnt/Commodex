"""Nth-best rainbow payoff selecting 1-based descending rank ``k`` (Section 14.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .base import BaseRainbowPayoff

__all__ = ("NthBestPayoff",)


@dataclass(frozen=True, kw_only=True)
class NthBestPayoff(BaseRainbowPayoff):
    """Rainbow payoff on the ``rank``-th highest comparable value ``X_(k)`` (1 = best, n = worst)."""

    rank: int = 1

    def __post_init__(self) -> None:
        super().__post_init__()
        if isinstance(self.rank, bool) or not isinstance(self.rank, int):
            raise TypeError(f"rank must be an int (got {type(self.rank).__name__})")
        if self.rank < 1 or self.rank > len(self.assets):
            raise ValueError(f"rank must be in [1, {len(self.assets)}] (got {self.rank})")

    def compute_rainbow_statistic(
        self, comparable: tuple[tuple[str, Decimal], ...]
    ) -> tuple[Decimal, tuple[str, ...]]:
        ranked = sorted(comparable, key=lambda item: item[1], reverse=True)
        chosen_id, chosen_val = ranked[self.rank - 1]
        return chosen_val, (f"rank={self.rank}", f"selected_asset={chosen_id}")
