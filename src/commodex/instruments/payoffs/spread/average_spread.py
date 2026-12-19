"""Average-price spread payoff computing ``S = sum(a_i * bar(P_i))`` over averaging legs (Section 13.1)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import ClassVar

from ..base import PayoffCapability
from .base import BaseSpreadPayoff, SpreadLegSpec

__all__ = ("AverageSpreadOptionPayoff",)


@dataclass(frozen=True, kw_only=True)
class AverageSpreadOptionPayoff(BaseSpreadPayoff):
    """Linear or option spread over average-price legs (preserving partial-fixing status)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.MULTI_ASSET, PayoffCapability.PATH_DEPENDENT, PayoffCapability.SCALAR}
    )

    legs: tuple[SpreadLegSpec, ...]

    def __post_init__(self) -> None:
        ls = tuple(replace(leg, is_average_series=True) for leg in self.legs)
        if not ls:
            raise ValueError("AverageSpreadOptionPayoff requires at least one SpreadLegSpec")
        object.__setattr__(self, "legs", ls)
        super().__post_init__()

    def get_legs(self) -> tuple[SpreadLegSpec, ...]:
        return self.legs
