"""Calendar spreads: two maturities of one product, with a stated buy and sell convention."""

from __future__ import annotations

from dataclasses import dataclass

from ...payoffs.spread.calendar import CalendarSpreadPayoff
from ..base import FuturesInstrument
from ..exceptions import FuturesValidationError
from .multi_leg import (
    FuturesStructureDefinition,
    SignConvention,
    StructureKind,
    StructureLeg,
)

__all__ = ["CalendarSpread", "calendar_spread"]


@dataclass(frozen=True, slots=True, kw_only=True)
class CalendarSpread:
    definition: FuturesStructureDefinition
    near: FuturesInstrument
    deferred: FuturesInstrument
    buyer_buys: str  # "near" or "deferred"

    def to_payoff(self, payoff_id: str, *, quantity=1, strike=0) -> CalendarSpreadPayoff:
        """Payoff on the quoted spread: near minus deferred when buying the spread buys the near month."""
        from decimal import Decimal

        return CalendarSpreadPayoff(payoff_id=payoff_id, currency=self.definition.currency,
                                    near_price_key=str(self.near.instrument_id),
                                    deferred_price_key=str(self.deferred.instrument_id),
                                    near_minus_deferred=self.buyer_buys == "near", quantity=Decimal(quantity),
                                    strike=Decimal(strike), description=self.definition.sign.quoted_as)


def calendar_spread(structure_id: str, near: FuturesInstrument, deferred: FuturesInstrument, *, buyer_buys: str,
                    source: str, contracts: int = 1, listed_spread_id: str | None = None) -> CalendarSpread:
    """A calendar spread. ``buyer_buys`` ("near" or "deferred") is the venue's convention, cited by ``source``.

    The spread is quoted as bought leg minus sold leg, so buying it gains when the quote rises.
    """
    if buyer_buys not in ("near", "deferred"):
        raise FuturesValidationError("buyer_buys is 'near' or 'deferred'")
    if near.product_id != deferred.product_id:
        raise FuturesValidationError("A calendar spread is two maturities of one product; use intercommodity")
    if near.maturity.start >= deferred.maturity.start:
        raise FuturesValidationError("The near contract matures before the deferred one")
    sign = 1 if buyer_buys == "near" else -1
    legs = (StructureLeg(leg_id="near", instrument=near, ratio=sign * contracts),
            StructureLeg(leg_id="deferred", instrument=deferred, ratio=-sign * contracts))
    quoted = "near minus deferred" if buyer_buys == "near" else "deferred minus near"
    definition = FuturesStructureDefinition(
        structure_id=structure_id, kind=StructureKind.CALENDAR, legs=legs, listed_spread_id=listed_spread_id,
        sign=SignConvention(buying_means=f"buy the {buyer_buys} contract, sell the other", quoted_as=quoted,
                            source=source, quote_divisor=contracts))
    return CalendarSpread(definition=definition, near=near, deferred=deferred, buyer_buys=buyer_buys)
