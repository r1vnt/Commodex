"""Spread call option payoff ``Q * max(S - K, 0)`` over any spread legs or spread definition (Section 13.2)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import BaseSpreadPayoff, SpreadLegSpec, SpreadPayoffMode

__all__ = ("SpreadCallOptionPayoff",)


@dataclass(frozen=True, kw_only=True)
class SpreadCallOptionPayoff(BaseSpreadPayoff):
    """Spread call option ``Q * max(sum(a_i * P_i) - C - K, 0)``."""

    legs: tuple[SpreadLegSpec, ...]
    mode: SpreadPayoffMode = SpreadPayoffMode.CALL

    def __post_init__(self) -> None:
        object.__setattr__(self, "mode", SpreadPayoffMode.CALL)
        ls = tuple(self.legs)
        if not ls:
            raise ValueError("SpreadCallOptionPayoff requires at least one SpreadLegSpec")
        object.__setattr__(self, "legs", ls)
        super().__post_init__()

    def get_legs(self) -> tuple[SpreadLegSpec, ...]:
        return self.legs
