"""Butterfly spread payoff ``w_1 * P_1 - w_2 * P_2 + w_3 * P_3`` (default 1 : -2 : 1) (Section 13.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from .base import BaseSpreadPayoff, SpreadLegSpec

__all__ = ("ButterflySpreadPayoff",)


@dataclass(frozen=True, kw_only=True)
class ButterflySpreadPayoff(BaseSpreadPayoff):
    """Weighted three-leg maturity butterfly spread ``w_front * P_front - w_belly * P_belly + w_back * P_back``."""

    front_price_key: str
    belly_price_key: str
    back_price_key: str
    front_weight: Decimal = Decimal("1")
    belly_weight: Decimal = Decimal("2")
    back_weight: Decimal = Decimal("1")

    def __post_init__(self) -> None:
        object.__setattr__(self, "front_price_key", _text(self.front_price_key, "front_price_key"))
        object.__setattr__(self, "belly_price_key", _text(self.belly_price_key, "belly_price_key"))
        object.__setattr__(self, "back_price_key", _text(self.back_price_key, "back_price_key"))
        object.__setattr__(self, "front_weight", _exact_decimal(self.front_weight, "front_weight"))
        object.__setattr__(self, "belly_weight", _exact_decimal(self.belly_weight, "belly_weight"))
        object.__setattr__(self, "back_weight", _exact_decimal(self.back_weight, "back_weight"))
        super().__post_init__()

    def get_legs(self) -> tuple[SpreadLegSpec, ...]:
        return (
            SpreadLegSpec(leg_id="front", price_key=self.front_price_key, coefficient=self.front_weight, role="wing_front"),
            SpreadLegSpec(leg_id="belly", price_key=self.belly_price_key, coefficient=-self.belly_weight, role="belly"),
            SpreadLegSpec(leg_id="back", price_key=self.back_price_key, coefficient=self.back_weight, role="wing_back"),
        )
