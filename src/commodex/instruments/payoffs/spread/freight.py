"""Freight / route differential spread payoff (Section 13.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from .base import BaseSpreadPayoff, SpreadLegSpec
from .normalisation import LegNormalisationSpec

__all__ = ("FreightSpreadPayoff",)


@dataclass(frozen=True, kw_only=True)
class FreightSpreadPayoff(BaseSpreadPayoff):
    """Differential between two freight routes, charter rates, or transport bases."""

    route_a_key: str
    route_b_key: str
    route_a_weight: Decimal = Decimal("1")
    route_b_weight: Decimal = Decimal("1")
    route_a_normalisation: LegNormalisationSpec | None = None
    route_b_normalisation: LegNormalisationSpec | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "route_a_key", _text(self.route_a_key, "route_a_key"))
        object.__setattr__(self, "route_b_key", _text(self.route_b_key, "route_b_key"))
        object.__setattr__(self, "route_a_weight", _exact_decimal(self.route_a_weight, "route_a_weight"))
        object.__setattr__(self, "route_b_weight", _exact_decimal(self.route_b_weight, "route_b_weight"))
        super().__post_init__()

    def get_legs(self) -> tuple[SpreadLegSpec, ...]:
        return (
            SpreadLegSpec(
                leg_id="route_a",
                price_key=self.route_a_key,
                coefficient=self.route_a_weight,
                normalisation=self.route_a_normalisation,
                role="route_a",
            ),
            SpreadLegSpec(
                leg_id="route_b",
                price_key=self.route_b_key,
                coefficient=-self.route_b_weight,
                normalisation=self.route_b_normalisation,
                role="route_b",
            ),
        )
