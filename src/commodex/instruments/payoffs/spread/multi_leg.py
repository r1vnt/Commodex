"""Arbitrary N-leg commodity spread payoff supporting independent normalisations and roles (Section 13.1)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import BaseSpreadPayoff, SpreadLegSpec

__all__ = ("MultiLegSpreadPayoff",)


@dataclass(frozen=True, kw_only=True)
class MultiLegSpreadPayoff(BaseSpreadPayoff):
    """General N-leg spread payoff ``S = sum_{i=1}^n a_i * P_i - C``."""

    legs: tuple[SpreadLegSpec, ...]

    def __post_init__(self) -> None:
        ls = tuple(self.legs)
        if len(ls) < 2:
            raise ValueError("MultiLegSpreadPayoff requires at least 2 legs")
        seen = {leg.leg_id for leg in ls}
        if len(seen) != len(ls):
            raise ValueError("MultiLegSpreadPayoff leg_ids must be unique")
        object.__setattr__(self, "legs", ls)
        super().__post_init__()

    def get_legs(self) -> tuple[SpreadLegSpec, ...]:
        return self.legs
