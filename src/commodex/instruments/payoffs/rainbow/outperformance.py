"""Outperformance rainbow option ``Q * max(X_1 - X_2 - K, 0)`` (Section 14.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..spread.base import SpreadPayoffMode
from .base import BaseRainbowPayoff

__all__ = ("OutperformancePayoff",)


@dataclass(frozen=True, kw_only=True)
class OutperformancePayoff(BaseRainbowPayoff):
    """Two-asset outperformance payoff on comparable quantities ``X_1 - X_2``."""

    mode: SpreadPayoffMode = SpreadPayoffMode.CALL

    def __post_init__(self) -> None:
        super().__post_init__()
        if len(self.assets) != 2:
            raise ValueError(f"OutperformancePayoff requires exactly 2 assets (got {len(self.assets)})")

    def compute_rainbow_statistic(
        self, comparable: tuple[tuple[str, Decimal], ...]
    ) -> tuple[Decimal, tuple[str, ...]]:
        (id1, x1), (id2, x2) = comparable
        diff = x1 - x2
        return diff, (f"outperformer={id1}", f"benchmark_asset={id2}")
