"""Ratio spread payoff ``r_1 * P_1 - r_2 * P_2`` with explicit contractual leg ratios (Section 13.1 & 13.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from .base import BaseSpreadPayoff, SpreadLegSpec
from .normalisation import LegNormalisationSpec

__all__ = ("RatioSpreadPayoff",)


@dataclass(frozen=True, kw_only=True)
class RatioSpreadPayoff(BaseSpreadPayoff):
    """Contractual ratio spread ``(r_1 * P_1 - r_2 * P_2) / divisor`` with explicit ratios."""

    leg_1_key: str
    leg_2_key: str
    ratio_1: Decimal
    ratio_2: Decimal
    divisor: Decimal = Decimal("1")
    leg_1_normalisation: LegNormalisationSpec | None = None
    leg_2_normalisation: LegNormalisationSpec | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "leg_1_key", _text(self.leg_1_key, "leg_1_key"))
        object.__setattr__(self, "leg_2_key", _text(self.leg_2_key, "leg_2_key"))
        object.__setattr__(self, "ratio_1", _exact_decimal(self.ratio_1, "ratio_1"))
        object.__setattr__(self, "ratio_2", _exact_decimal(self.ratio_2, "ratio_2"))
        div = _exact_decimal(self.divisor, "divisor")
        if div <= Decimal("0"):
            raise ValueError(f"divisor must be strictly positive (got {div})")
        object.__setattr__(self, "divisor", div)
        super().__post_init__()

    def get_legs(self) -> tuple[SpreadLegSpec, ...]:
        return (
            SpreadLegSpec(
                leg_id="leg_1",
                price_key=self.leg_1_key,
                coefficient=self.ratio_1 / self.divisor,
                normalisation=self.leg_1_normalisation,
                role="leg_1",
            ),
            SpreadLegSpec(
                leg_id="leg_2",
                price_key=self.leg_2_key,
                coefficient=-(self.ratio_2 / self.divisor),
                normalisation=self.leg_2_normalisation,
                role="leg_2",
            ),
        )
