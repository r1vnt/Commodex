"""General linear spread payoff ``Q * (sum(a_i * P_i) - K)`` (Section 13.2)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import BaseSpreadPayoff, SpreadLegSpec, SpreadPayoffMode

__all__ = ("LinearSpreadPayoff",)


@dataclass(frozen=True, kw_only=True)
class LinearSpreadPayoff(BaseSpreadPayoff):
    """General linear spread ``Q * (sum(a_i * P_i) - C - K)`` across arbitrary normalised legs."""

    legs: tuple[SpreadLegSpec, ...]
    mode: SpreadPayoffMode = SpreadPayoffMode.LINEAR

    def __post_init__(self) -> None:
        ls = tuple(self.legs)
        if not ls:
            raise ValueError("LinearSpreadPayoff requires at least one SpreadLegSpec")
        for leg in ls:
            if not isinstance(leg, SpreadLegSpec):
                raise TypeError("All legs must be SpreadLegSpec instances")
        object.__setattr__(self, "legs", ls)
        super().__post_init__()

    def get_legs(self) -> tuple[SpreadLegSpec, ...]:
        return self.legs
