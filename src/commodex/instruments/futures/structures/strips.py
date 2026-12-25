"""Strips: consecutive maturities of one product, equal or weighted by quantity.

The quoted price of a strip is the quantity-weighted average of its legs.
An equal strip executes as a listed-style strip; a weighted strip executes
as a multi-leg package with its own whole-contract sizes.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from itertools import pairwise

from ...payoffs.spread.base import SpreadLegSpec
from ...payoffs.spread.linear import LinearSpreadPayoff
from ..base import FuturesInstrument
from ..exceptions import FuturesValidationError
from .multi_leg import (
    FuturesStructureDefinition,
    SignConvention,
    StructureKind,
    StructureLeg,
    payoff_scale,
)

__all__ = ["Strip", "strip"]


@dataclass(frozen=True, slots=True, kw_only=True)
class Strip:
    definition: FuturesStructureDefinition

    @property
    def total_contracts(self) -> int:
        return sum(abs(leg.contracts) for leg in self.definition.legs)

    def average_price(self, prices) -> Decimal:
        return self.definition.quoted(prices)

    def to_payoff(self, payoff_id: str, *, quantity=1, strike=0) -> LinearSpreadPayoff:
        """Payoff on the strip's average price: quantity x (average - strike).

        The legs keep whole-contract coefficients; the division by the total
        is carried in the quantity (at the structure's precision), so no
        weight is rounded before evaluation.
        """
        q, k = payoff_scale(self.definition, quantity, strike, True)
        legs = tuple(SpreadLegSpec(leg_id=leg.leg_id, price_key=leg.instrument_id, coefficient=abs(leg.ratio))
                     for leg in self.definition.legs)
        return LinearSpreadPayoff(payoff_id=payoff_id, currency=self.definition.currency, legs=legs, quantity=q,
                                  strike=k, description="quantity-weighted strip average")


def strip(structure_id: str, instruments: Sequence[FuturesInstrument], *, contracts: Sequence[int] | int = 1,
          side: str = "buy", source: str = "strip definition",
          listed: Sequence[FuturesInstrument] | None = None) -> Strip:
    """A strip over ``instruments`` (consecutive maturities, in order); ``contracts`` per leg or one size for all.

    Without ``listed``, consecutive means each maturity starts the day after
    the previous one ends. With ``listed`` (the product's listed maturities,
    for example a quarterly or irregular cycle), consecutive means adjacent
    in that listing: no listed maturity may be skipped.
    """
    instruments = tuple(instruments)
    sizes = (contracts,) * len(instruments) if isinstance(contracts, int) else tuple(contracts)
    if len(sizes) != len(instruments):
        raise FuturesValidationError("Give one contract count per maturity")
    if any(type(s) is not int or s <= 0 for s in sizes):
        raise FuturesValidationError("Strip sizes are positive whole contracts")
    if len({i.product_id for i in instruments}) != 1:
        raise FuturesValidationError("A strip is one product")
    if listed is None:
        for a, b in pairwise(instruments):
            if (b.maturity.start - a.maturity.end).days != 1:
                raise FuturesValidationError(f"{b.instrument_id} does not follow {a.instrument_id}: strip "
                                             "maturities are consecutive (pass listed= for a listing cycle with gaps)")
    else:
        cycle = sorted((i for i in listed if i.product_id == instruments[0].product_id),
                       key=lambda i: (i.maturity.start, i.maturity.end))
        position = {str(i.instrument_id): n for n, i in enumerate(cycle)}
        for inst in instruments:
            if str(inst.instrument_id) not in position:
                raise FuturesValidationError(f"{inst.instrument_id} is not among the listed maturities")
        for a, b in pairwise(instruments):
            if position[str(b.instrument_id)] != position[str(a.instrument_id)] + 1:
                raise FuturesValidationError(f"{b.instrument_id} does not follow {a.instrument_id} in the listing "
                                             "cycle: strip maturities are consecutive")
    if side not in ("buy", "sell"):
        raise FuturesValidationError("side is 'buy' or 'sell'")
    sign = 1 if side == "buy" else -1
    legs = tuple(StructureLeg(leg_id=f"m{i + 1}", instrument=inst, ratio=sign * size)
                 for i, (inst, size) in enumerate(zip(instruments, sizes, strict=True)))
    definition = FuturesStructureDefinition(
        structure_id=structure_id, kind=StructureKind.STRIP, legs=legs,
        sign=SignConvention(buying_means=f"{side} every maturity", quoted_as="quantity-weighted average price",
                            source=source, quote_sign=sign, quote_divisor=sum(sizes)))
    return Strip(definition=definition)
