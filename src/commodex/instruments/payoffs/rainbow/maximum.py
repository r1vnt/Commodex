"""Maximum rainbow statistic ``max_i X_i`` (Section 14.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Sequence

from ..primitives.types import _exact_decimal
from ..spread.base import SpreadPayoffMode
from .base import BaseRainbowPayoff

__all__ = (
    "compute_rainbow_maximum",
    "MaximumRainbowPayoff",
)


def compute_rainbow_maximum(values: Sequence[tuple[str, Decimal]]) -> tuple[str, Decimal]:
    """Return ``(winner_asset_id, max_value)`` across comparable ``(asset_id, X_i)`` pairs."""
    if not values:
        raise ValueError("values must be non-empty")
    best_id, best_val = values[0][0], _exact_decimal(values[0][1], "value")
    for aid, raw in values[1:]:
        v = _exact_decimal(raw, "value")
        if v > best_val:
            best_id, best_val = aid, v
    return best_id, best_val


@dataclass(frozen=True, kw_only=True)
class MaximumRainbowPayoff(BaseRainbowPayoff):
    """Rainbow payoff returning ``Q * (max_i X_i - K)`` (or call/put depending on ``mode``)."""

    mode: SpreadPayoffMode = SpreadPayoffMode.LINEAR

    def compute_rainbow_statistic(
        self, comparable: tuple[tuple[str, Decimal], ...]
    ) -> tuple[Decimal, tuple[str, ...]]:
        winner_id, max_val = compute_rainbow_maximum(comparable)
        return max_val, (f"best_asset={winner_id}",)
