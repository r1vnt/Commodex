"""Weighted spread payoff ``S = sum(w_i * P_i)`` with explicit weight vector (Section 13.1 & 13.2)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import BaseSpreadPayoff, SpreadLegSpec

__all__ = ("WeightedSpreadPayoff",)


@dataclass(frozen=True, kw_only=True)
class WeightedSpreadPayoff(BaseSpreadPayoff):
    """Weighted spread combining legs with explicit contractual weights/ratios."""

    legs: tuple[SpreadLegSpec, ...]

    def __post_init__(self) -> None:
        ls = tuple(self.legs)
        if len(ls) < 2:
            raise ValueError("WeightedSpreadPayoff requires at least 2 SpreadLegSpec legs")
        object.__setattr__(self, "legs", ls)
        super().__post_init__()

    def get_legs(self) -> tuple[SpreadLegSpec, ...]:
        return self.legs
