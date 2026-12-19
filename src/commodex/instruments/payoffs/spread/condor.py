"""Condor spread payoff ``w_1 * P_1 - w_2 * P_2 - w_3 * P_3 + w_4 * P_4`` (default 1 : -1 : -1 : 1) (Section 13.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from .base import BaseSpreadPayoff, SpreadLegSpec

__all__ = ("CondorSpreadPayoff",)


@dataclass(frozen=True, kw_only=True)
class CondorSpreadPayoff(BaseSpreadPayoff):
    """Weighted four-leg curve condor spread ``w_1 * P_1 - w_2 * P_2 - w_3 * P_3 + w_4 * P_4``."""

    leg_1_key: str
    leg_2_key: str
    leg_3_key: str
    leg_4_key: str
    weight_1: Decimal = Decimal("1")
    weight_2: Decimal = Decimal("1")
    weight_3: Decimal = Decimal("1")
    weight_4: Decimal = Decimal("1")

    def __post_init__(self) -> None:
        object.__setattr__(self, "leg_1_key", _text(self.leg_1_key, "leg_1_key"))
        object.__setattr__(self, "leg_2_key", _text(self.leg_2_key, "leg_2_key"))
        object.__setattr__(self, "leg_3_key", _text(self.leg_3_key, "leg_3_key"))
        object.__setattr__(self, "leg_4_key", _text(self.leg_4_key, "leg_4_key"))
        object.__setattr__(self, "weight_1", _exact_decimal(self.weight_1, "weight_1"))
        object.__setattr__(self, "weight_2", _exact_decimal(self.weight_2, "weight_2"))
        object.__setattr__(self, "weight_3", _exact_decimal(self.weight_3, "weight_3"))
        object.__setattr__(self, "weight_4", _exact_decimal(self.weight_4, "weight_4"))
        super().__post_init__()

    def get_legs(self) -> tuple[SpreadLegSpec, ...]:
        return (
            SpreadLegSpec(leg_id="leg_1", price_key=self.leg_1_key, coefficient=self.weight_1, role="outer_near"),
            SpreadLegSpec(leg_id="leg_2", price_key=self.leg_2_key, coefficient=-self.weight_2, role="inner_near"),
            SpreadLegSpec(leg_id="leg_3", price_key=self.leg_3_key, coefficient=-self.weight_3, role="inner_far"),
            SpreadLegSpec(leg_id="leg_4", price_key=self.leg_4_key, coefficient=self.weight_4, role="outer_far"),
        )
