"""Interseason spread payoff (e.g. Summer vs Winter gas/power spread) (Section 13.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from .base import BaseSpreadPayoff, SpreadLegSpec
from .normalisation import LegNormalisationSpec

__all__ = ("InterseasonSpreadPayoff",)


@dataclass(frozen=True, kw_only=True)
class InterseasonSpreadPayoff(BaseSpreadPayoff):
    """Summer-minus-Winter (or Winter-minus-Summer) seasonal commodity spread."""

    summer_price_key: str
    winter_price_key: str
    summer_minus_winter: bool = True
    summer_normalisation: LegNormalisationSpec | None = None
    winter_normalisation: LegNormalisationSpec | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "summer_price_key", _text(self.summer_price_key, "summer_price_key"))
        object.__setattr__(self, "winter_price_key", _text(self.winter_price_key, "winter_price_key"))
        super().__post_init__()

    def get_legs(self) -> tuple[SpreadLegSpec, ...]:
        s = Decimal("1") if self.summer_minus_winter else Decimal("-1")
        return (
            SpreadLegSpec(
                leg_id="summer",
                price_key=self.summer_price_key,
                coefficient=s,
                normalisation=self.summer_normalisation,
                role="summer",
            ),
            SpreadLegSpec(
                leg_id="winter",
                price_key=self.winter_price_key,
                coefficient=-s,
                normalisation=self.winter_normalisation,
                role="winter",
            ),
        )
