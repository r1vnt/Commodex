"""Calendar spread payoff ``P_near - P_deferred`` (or reversed) (Section 13.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from .base import BaseSpreadPayoff, SpreadLegSpec
from .normalisation import LegNormalisationSpec

__all__ = ("CalendarSpreadPayoff",)


@dataclass(frozen=True, kw_only=True)
class CalendarSpreadPayoff(BaseSpreadPayoff):
    """Near-period minus deferred-period maturity spread (or deferred - near when ``near_minus_deferred=False``)."""

    near_price_key: str
    deferred_price_key: str
    near_minus_deferred: bool = True
    near_normalisation: LegNormalisationSpec | None = None
    deferred_normalisation: LegNormalisationSpec | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "near_price_key", _text(self.near_price_key, "near_price_key"))
        object.__setattr__(self, "deferred_price_key", _text(self.deferred_price_key, "deferred_price_key"))
        super().__post_init__()

    def get_legs(self) -> tuple[SpreadLegSpec, ...]:
        s = Decimal("1") if self.near_minus_deferred else Decimal("-1")
        return (
            SpreadLegSpec(
                leg_id="near", price_key=self.near_price_key, coefficient=s, normalisation=self.near_normalisation, role="near"
            ),
            SpreadLegSpec(
                leg_id="deferred",
                price_key=self.deferred_price_key,
                coefficient=-s,
                normalisation=self.deferred_normalisation,
                role="deferred",
            ),
        )
