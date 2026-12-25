"""Butterflies and condors: three or four maturities with declared ratios.

Buying the structure buys the wings and sells the body (``wings``), or the
reverse (``body``), as the venue states. The quoted price is wings minus
body, matching the existing butterfly and condor payoffs.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from itertools import pairwise

from ...payoffs.spread.butterfly import ButterflySpreadPayoff
from ...payoffs.spread.condor import CondorSpreadPayoff
from ..base import FuturesInstrument
from ..exceptions import FuturesValidationError
from .multi_leg import (
    FuturesStructureDefinition,
    SignConvention,
    StructureKind,
    StructureLeg,
)

__all__ = ["Butterfly", "butterfly", "condor"]


@dataclass(frozen=True, slots=True, kw_only=True)
class Butterfly:
    definition: FuturesStructureDefinition
    ratios: tuple[int, ...]

    def to_payoff(self, payoff_id: str, *, quantity=1, strike=0):
        """Wings-minus-body payoff (the quoted spread before the divisor)."""
        keys = [leg.instrument_id for leg in self.definition.legs]
        common = {"payoff_id": payoff_id, "currency": self.definition.currency, "quantity": Decimal(quantity),
                  "strike": Decimal(strike), "description": self.definition.sign.quoted_as}
        if len(keys) == 3:
            return ButterflySpreadPayoff(front_price_key=keys[0], belly_price_key=keys[1], back_price_key=keys[2],
                                         front_weight=Decimal(self.ratios[0]), belly_weight=Decimal(self.ratios[1]),
                                         back_weight=Decimal(self.ratios[2]), **common)
        return CondorSpreadPayoff(leg_1_key=keys[0], leg_2_key=keys[1], leg_3_key=keys[2], leg_4_key=keys[3],
                                  weight_1=Decimal(self.ratios[0]), weight_2=Decimal(self.ratios[1]),
                                  weight_3=Decimal(self.ratios[2]), weight_4=Decimal(self.ratios[3]), **common)


def _build(structure_id, instruments, ratios, *, buyer_buys, source, kind, listed_spread_id):
    instruments = tuple(instruments)
    ratios = tuple(ratios)
    if len({i.product_id for i in instruments}) != 1:
        raise FuturesValidationError(f"A {kind.value} is several maturities of one product")
    if any(type(r) is not int or r <= 0 for r in ratios):
        raise FuturesValidationError("Butterfly and condor ratios are positive whole contracts")
    for a, b in pairwise(instruments):
        if a.maturity.start >= b.maturity.start:
            raise FuturesValidationError("List the legs in maturity order")
    n = len(instruments)
    wing = lambda i: i in (0, n - 1)
    if sum(r for i, r in enumerate(ratios) if wing(i)) != sum(r for i, r in enumerate(ratios) if not wing(i)):
        raise FuturesValidationError("The wings and the body must balance (e.g. 1-2-1 or 1-1-1-1)")
    if buyer_buys not in ("wings", "body"):
        raise FuturesValidationError("buyer_buys is 'wings' or 'body'")
    sign = 1 if buyer_buys == "wings" else -1
    legs = tuple(StructureLeg(leg_id=f"leg{i + 1}", instrument=inst, ratio=(sign if wing(i) else -sign) * r)
                 for i, (inst, r) in enumerate(zip(instruments, ratios, strict=True)))
    definition = FuturesStructureDefinition(
        structure_id=structure_id, kind=kind, legs=legs, listed_spread_id=listed_spread_id,
        sign=SignConvention(buying_means=f"buy the {buyer_buys}", quoted_as="wings minus body", source=source,
                            quote_sign=sign))
    return Butterfly(definition=definition, ratios=ratios)


def butterfly(structure_id: str, instruments: Sequence[FuturesInstrument], *, ratios=(1, 2, 1), buyer_buys: str,
              source: str, listed_spread_id: str | None = None) -> Butterfly:
    if len(instruments) != 3 or len(ratios) != 3:
        raise FuturesValidationError("A butterfly has three maturities and three ratios")
    return _build(structure_id, instruments, ratios, buyer_buys=buyer_buys, source=source,
                  kind=StructureKind.BUTTERFLY, listed_spread_id=listed_spread_id)


def condor(structure_id: str, instruments: Sequence[FuturesInstrument], *, ratios=(1, 1, 1, 1), buyer_buys: str,
           source: str, listed_spread_id: str | None = None) -> Butterfly:
    if len(instruments) != 4 or len(ratios) != 4:
        raise FuturesValidationError("A condor has four maturities and four ratios")
    return _build(structure_id, instruments, ratios, buyer_buys=buyer_buys, source=source, kind=StructureKind.CONDOR,
                  listed_spread_id=listed_spread_id)
