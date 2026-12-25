"""Location and quality spreads: related benchmarks at different places or grades.

Both legs must be the same commodity in the same price unit (after any
stated conversion); they differ in delivery location or grade.
"""

from __future__ import annotations

from dataclasses import dataclass

from ...payoffs.spread.location import LocationSpreadPayoff
from ...payoffs.spread.quality import QualitySpreadPayoff
from ..base import FuturesInstrument
from ..exceptions import FuturesValidationError
from .intercommodity import leg_terms, price_factor
from .multi_leg import (
    FuturesStructureDefinition,
    LegFx,
    SignConvention,
    StructureKind,
    StructureLeg,
    leg_normalisation,
    payoff_scale,
)

__all__ = ["RelativeSpread", "location_spread", "quality_spread"]


@dataclass(frozen=True, slots=True, kw_only=True)
class RelativeSpread:
    definition: FuturesStructureDefinition

    def to_payoff(self, payoff_id: str, *, quantity=1, strike=0, per_quote_unit: bool = False):
        """First leg minus second leg (per contract with ``per_quote_unit``)."""
        first, second = self.definition.legs
        q, k = payoff_scale(self.definition, quantity, strike, per_quote_unit)

        def norm(leg):
            return leg_normalisation(self.definition, leg)

        common = {"payoff_id": payoff_id, "currency": self.definition.currency, "quantity": q, "strike": k,
                  "description": self.definition.sign.quoted_as}
        if self.definition.kind is StructureKind.LOCATION:
            return LocationSpreadPayoff(primary_location_key=first.instrument_id,
                                        secondary_location_key=second.instrument_id,
                                        primary_normalisation=norm(first), secondary_normalisation=norm(second),
                                        **common)
        return QualitySpreadPayoff(primary_grade_key=first.instrument_id, secondary_grade_key=second.instrument_id,
                                   primary_normalisation=norm(first), secondary_normalisation=norm(second), **common)


def _relative(kind, structure_id, first, second, *, differs_by, buyer_buys, source, price_unit, contracts,
              settlement_currency=None, fx=None, precision=34):
    if buyer_buys not in ("first", "second"):
        raise FuturesValidationError("buyer_buys is 'first' or 'second'")
    sign = 1 if buyer_buys == "first" else -1
    legs = []
    for leg_id, inst, s in (("first", first, sign), ("second", second, -sign)):
        factor = price_factor(inst, price_unit, precision=precision)
        legs.append(StructureLeg(leg_id=leg_id, instrument=inst, ratio=s * contracts,
                                 **leg_terms(factor, inst, fx)))
    definition = FuturesStructureDefinition(
        structure_id=structure_id, kind=kind, legs=tuple(legs), settlement_currency=settlement_currency,
        precision=precision,
        sign=SignConvention(buying_means=f"buy the {buyer_buys} {differs_by}", quoted_as=f"first minus second "
                            f"{differs_by}, per {price_unit}", source=source, quote_sign=sign,
                            quote_divisor=contracts))
    return RelativeSpread(definition=definition)


def location_spread(structure_id: str, first: FuturesInstrument, second: FuturesInstrument, *, buyer_buys: str,
                    source: str, price_unit: str, contracts: int = 1,
                    settlement_currency: str | None = None, fx: dict[str, LegFx] | None = None,
                    precision: int = 34) -> RelativeSpread:
    first_locs = {loc.location_id for loc in (first.delivery_terms.locations if first.delivery_terms else ())}
    second_locs = {loc.location_id for loc in (second.delivery_terms.locations if second.delivery_terms else ())}
    if first_locs and second_locs and first_locs == second_locs:
        raise FuturesValidationError("A location spread needs legs at different locations")
    return _relative(StructureKind.LOCATION, structure_id, first, second, differs_by="location",
                     buyer_buys=buyer_buys, source=source, price_unit=price_unit, contracts=contracts,
                     settlement_currency=settlement_currency, fx=fx, precision=precision)


def quality_spread(structure_id: str, first: FuturesInstrument, second: FuturesInstrument, *, buyer_buys: str,
                   source: str, price_unit: str, contracts: int = 1,
                    settlement_currency: str | None = None, fx: dict[str, LegFx] | None = None,
                    precision: int = 34) -> RelativeSpread:
    first_grades = {g.grade_id for g in (first.delivery_terms.grades if first.delivery_terms else ())}
    second_grades = {g.grade_id for g in (second.delivery_terms.grades if second.delivery_terms else ())}
    if first_grades and second_grades and first_grades == second_grades:
        raise FuturesValidationError("A quality spread needs legs of different grades")
    return _relative(StructureKind.QUALITY, structure_id, first, second, differs_by="grade", buyer_buys=buyer_buys,
                     source=source, price_unit=price_unit, contracts=contracts,
                     settlement_currency=settlement_currency, fx=fx, precision=precision)
