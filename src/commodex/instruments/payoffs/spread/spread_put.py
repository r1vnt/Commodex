"""Spread put option payoff ``Q * max(K - S, 0)`` over any spread legs or spread definition (Section 13.2)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import BaseSpreadPayoff, SpreadLegSpec, SpreadPayoffMode

__all__ = ("SpreadPutOptionPayoff",)


@dataclass(frozen=True, kw_only=True)
class SpreadPutOptionPayoff(BaseSpreadPayoff):
    """Spread put option ``Q * max(K - (sum(a_i * P_i) - C), 0)``."""

    legs: tuple[SpreadLegSpec, ...]
    mode: SpreadPayoffMode = SpreadPayoffMode.PUT

    def __post_init__(self) -> None:
        object.__setattr__(self, "mode", SpreadPayoffMode.PUT)
        ls = tuple(self.legs)
        if not ls:
            raise ValueError("SpreadPutOptionPayoff requires at least one SpreadLegSpec")
        object.__setattr__(self, "legs", ls)
        super().__post_init__()

    def get_legs(self) -> tuple[SpreadLegSpec, ...]:
        return self.legs
