"""Intercommodity spread payoff ``a_1 * P_1 - a_2 * P_2`` with explicit contractual conversion ratios (Section 13.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from .base import BaseSpreadPayoff, SpreadLegSpec
from .normalisation import LegNormalisationSpec

__all__ = ("IntercommoditySpreadPayoff",)


@dataclass(frozen=True, kw_only=True)
class IntercommoditySpreadPayoff(BaseSpreadPayoff):
    """Spread between two distinct commodities with explicit contractual coefficients and normalisations."""

    primary_commodity_key: str
    secondary_commodity_key: str
    primary_ratio: Decimal = Decimal("1")
    secondary_ratio: Decimal = Decimal("1")
    primary_normalisation: LegNormalisationSpec | None = None
    secondary_normalisation: LegNormalisationSpec | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "primary_commodity_key", _text(self.primary_commodity_key, "primary_commodity_key"))
        object.__setattr__(self, "secondary_commodity_key", _text(self.secondary_commodity_key, "secondary_commodity_key"))
        object.__setattr__(self, "primary_ratio", _exact_decimal(self.primary_ratio, "primary_ratio"))
        object.__setattr__(self, "secondary_ratio", _exact_decimal(self.secondary_ratio, "secondary_ratio"))
        super().__post_init__()

    def get_legs(self) -> tuple[SpreadLegSpec, ...]:
        return (
            SpreadLegSpec(
                leg_id="commodity_1",
                price_key=self.primary_commodity_key,
                coefficient=self.primary_ratio,
                normalisation=self.primary_normalisation,
                role="primary",
            ),
            SpreadLegSpec(
                leg_id="commodity_2",
                price_key=self.secondary_commodity_key,
                coefficient=-self.secondary_ratio,
                normalisation=self.secondary_normalisation,
                role="secondary",
            ),
        )
