"""Interexchange / cross-venue spread payoff (e.g. LME vs COMEX, ICE vs NYMEX) (Section 13.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from .base import BaseSpreadPayoff, SpreadLegSpec
from .normalisation import LegNormalisationSpec

__all__ = ("InterexchangeSpreadPayoff",)


@dataclass(frozen=True, kw_only=True)
class InterexchangeSpreadPayoff(BaseSpreadPayoff):
    """Cross-exchange arbitrage / venue differential with explicit per-venue unit and FX normalisation."""

    venue_a_price_key: str
    venue_b_price_key: str
    venue_a_normalisation: LegNormalisationSpec | None = None
    venue_b_normalisation: LegNormalisationSpec | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "venue_a_price_key", _text(self.venue_a_price_key, "venue_a_price_key"))
        object.__setattr__(self, "venue_b_price_key", _text(self.venue_b_price_key, "venue_b_price_key"))
        super().__post_init__()

    def get_legs(self) -> tuple[SpreadLegSpec, ...]:
        return (
            SpreadLegSpec(
                leg_id="venue_a",
                price_key=self.venue_a_price_key,
                coefficient=Decimal("1"),
                normalisation=self.venue_a_normalisation,
                role="venue_a",
            ),
            SpreadLegSpec(
                leg_id="venue_b",
                price_key=self.venue_b_price_key,
                coefficient=Decimal("-1"),
                normalisation=self.venue_b_normalisation,
                role="venue_b",
            ),
        )
