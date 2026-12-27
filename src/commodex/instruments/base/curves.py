"""Curve declarations shared by every instrument family.

A curve must say whether it holds futures prices or forward prices. The two
differ when interest rates move with the underlying: futures prices are
marked to market daily, forward prices settle at maturity. A valuation must
therefore never read one kind as the other without a stated convexity
adjustment. Curves are declared here, never fetched or built.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from .exceptions import InstrumentValidationError

__all__ = ["CurveDeclaration", "CurveKind", "CurveRole"]


class CurveKind(StrEnum):
    FUTURES_PRICES = "futures_prices"  # marked to market daily: what a futures holding is valued against
    FORWARD_PRICES = "forward_prices"  # settled at maturity: differs from futures when rates move with prices


class CurveRole(StrEnum):
    PRICE = "price"
    DISCOUNT = "discount"
    FX = "fx"


@dataclass(frozen=True, slots=True, kw_only=True)
class CurveDeclaration:
    """A curve as its supplier describes it. ``kind`` has no default: it must be declared."""

    curve_id: str
    kind: CurveKind
    commodity_id: str
    currency: str
    unit: str | None = None
    source: str = ""
    convexity_adjustment: str | None = None  # how forward prices were converted to futures prices, if they were

    def __post_init__(self):
        if not self.curve_id or not self.commodity_id or not self.currency:
            raise InstrumentValidationError("A curve names itself, its commodity and its currency")
        object.__setattr__(self, "kind", CurveKind(self.kind))

    @property
    def futures_equivalent(self) -> bool:
        """Holds futures prices, or forward prices with a stated convexity adjustment."""
        return self.kind is CurveKind.FUTURES_PRICES or bool(self.convexity_adjustment)
