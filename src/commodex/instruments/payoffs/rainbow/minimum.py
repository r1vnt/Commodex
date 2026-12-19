"""Minimum rainbow statistic ``min_i X_i`` (Section 14.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Sequence

from ..primitives.types import _exact_decimal
from ..spread.base import SpreadPayoffMode
from .base import BaseRainbowPayoff

__all__ = (
    "compute_rainbow_minimum",
    "MinimumRainbowPayoff",
)


def compute_rainbow_minimum(values: Sequence[tuple[str, Decimal]]) -> tuple[str, Decimal]:
    """Return ``(worst_asset_id, min_value)`` across comparable ``(asset_id, X_i)`` pairs."""
    if not values:
        raise ValueError("values must be non-empty")
    worst_id, worst_val = values[0][0], _exact_decimal(values[0][1], "value")
    for aid, raw in values[1:]:
        v = _exact_decimal(raw, "value")
        if v < worst_val:
            worst_id, worst_val = aid, v
    return worst_id, worst_val


@dataclass(frozen=True, kw_only=True)
class MinimumRainbowPayoff(BaseRainbowPayoff):
    """Rainbow payoff returning ``Q * (min_i X_i - K)`` (or call/put depending on ``mode``)."""

    mode: SpreadPayoffMode = SpreadPayoffMode.LINEAR

    def compute_rainbow_statistic(
        self, comparable: tuple[tuple[str, Decimal], ...]
    ) -> tuple[Decimal, tuple[str, ...]]:
        worst_id, min_val = compute_rainbow_minimum(comparable)
        return min_val, (f"worst_asset={worst_id}",)
