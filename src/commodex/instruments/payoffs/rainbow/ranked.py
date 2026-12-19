"""Ranked rainbow payoff applying explicit rank weights to sorted ``X_(1) >= ... >= X_(n)`` (Section 14.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..primitives.types import _exact_decimal
from .base import BaseRainbowPayoff

__all__ = ("RankedRainbowPayoff",)


@dataclass(frozen=True, kw_only=True)
class RankedRainbowPayoff(BaseRainbowPayoff):
    """Rainbow payoff sorting comparable values descending and weighting by ``rank_weights``."""

    rank_weights: tuple[Decimal, ...]

    def __post_init__(self) -> None:
        super().__post_init__()
        rw = tuple(_exact_decimal(w, "rank_weight") for w in self.rank_weights)
        if len(rw) != len(self.assets):
            raise ValueError(
                f"rank_weights length ({len(rw)}) must equal number of assets ({len(self.assets)})"
            )
        object.__setattr__(self, "rank_weights", rw)

    def compute_rainbow_statistic(
        self, comparable: tuple[tuple[str, Decimal], ...]
    ) -> tuple[Decimal, tuple[str, ...]]:
        ranked = sorted(comparable, key=lambda item: item[1], reverse=True)
        total = sum((w * val for w, (_, val) in zip(self.rank_weights, ranked)), Decimal("0"))
        order = ",".join(aid for aid, _ in ranked)
        return total, (f"rank_order={order}",)
