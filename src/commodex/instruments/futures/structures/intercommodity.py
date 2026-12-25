"""Intercommodity spreads: different products, with explicit unit conversion.

Each leg's quoted price is converted into one structure price unit (for
example USD per barrel) before the legs are combined. A conversion that is
purely a change of unit (gallons to barrels, cents to dollars) is derived
exactly; one that needs a physical property (density, heat content) must be
supplied with its source.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, localcontext
from typing import NamedTuple

from ...base.support.batch import exact_decimal_of, exact_factor
from ...payoffs.spread.intercommodity import IntercommoditySpreadPayoff
from ...payoffs.spread.normalisation import LegNormalisationSpec
from ..base import FuturesInstrument
from ..exceptions import FuturesValidationError, InvalidFuturesQuantityError
from ..types import exact_decimal
from .multi_leg import (
    FuturesStructureDefinition,
    LegFx,
    SignConvention,
    StructureKind,
    StructureLeg,
    leg_normalisation,
    payoff_scale,
)

__all__ = ["Intercommodity", "PriceFactor", "intercommodity_spread", "price_factor"]


class PriceFactor(NamedTuple):
    factor: Decimal
    source: str
    exact: bool  # False: a pure unit change with no finite decimal form, rounded to the stated precision


def _quote_unit(instrument: FuturesInstrument) -> str:
    unit = instrument.economics.quotation_unit
    if "/" not in unit:
        raise FuturesValidationError(f"{instrument.instrument_id} quotes in {unit!r}; cannot tell its quantity unit")
    return unit.split("/", 1)[1].strip()


def price_factor(instrument: FuturesInstrument, price_unit: str, *, supplied: Decimal | None = None,
                 source: str = "", precision: int = 34) -> PriceFactor:
    """The factor turning ``instrument``'s quoted price into settlement currency per ``price_unit``.

    Derived from the price scale and a pure unit change. A unit change with
    no finite decimal form (per barrel to per gallon is 1/42) is carried to
    ``precision`` significant digits and flagged ``exact=False``. A change
    needing a physical property (density, heat content) is never derived:
    ``supplied`` (with ``source``) is required.
    """
    economics = instrument.economics
    leg_unit = _quote_unit(instrument)
    if supplied is not None:
        if not source.strip():
            raise FuturesValidationError(f"{instrument.instrument_id}: a supplied conversion names its source")
        return PriceFactor(exact_decimal(supplied, "supplied factor", positive=True, allow_zero=False), source, True)
    if leg_unit == price_unit:
        unit_factor = Decimal(1)
    else:
        try:  # one price_unit holds this many of the leg's units
            fraction = exact_factor(price_unit, leg_unit, error=InvalidFuturesQuantityError)
        except InvalidFuturesQuantityError:
            raise FuturesValidationError(
                f"Converting {instrument.instrument_id} from per {leg_unit} to per {price_unit} needs a physical "
                "factor (density, heat content); supply it with its source") from None
        unit_factor = exact_decimal_of(fraction)
        if unit_factor != fraction:
            with localcontext() as ctx:
                ctx.prec = precision
                factor = economics.price_scale * (Decimal(fraction.numerator) / Decimal(fraction.denominator))
            note = (f"price scale {economics.price_scale} x {fraction} {leg_unit} per {price_unit}, rounded to "
                    f"{precision} significant digits")
            return PriceFactor(factor, note, False)
    factor = economics.price_scale * unit_factor
    note = f"price scale {economics.price_scale} x {unit_factor} {leg_unit} per {price_unit}"
    return PriceFactor(factor, note, True)


def leg_terms(factor: PriceFactor, instrument: FuturesInstrument, fx: Mapping[str, LegFx] | None) -> dict:
    """StructureLeg fields for a converted price factor and any FX conversion."""
    terms = {"price_factor": factor.factor, "factor_source": factor.source if factor.factor != 1 else "",
             "factor_exact": factor.exact}
    leg_fx = (fx or {}).get(str(instrument.instrument_id))
    if leg_fx is not None:
        terms.update(leg_fx.leg_fields())
    return terms


@dataclass(frozen=True, slots=True, kw_only=True)
class Intercommodity:
    definition: FuturesStructureDefinition
    price_unit: str

    def to_payoff(self, payoff_id: str, *, quantity=1, strike=0,
                  per_quote_unit: bool = False) -> IntercommoditySpreadPayoff:
        first, second = self.definition.legs
        q, k = payoff_scale(self.definition, quantity, strike, per_quote_unit)
        sign = self.definition.sign.quote_sign
        if sign * first.ratio < 0:
            raise FuturesValidationError("The intercommodity payoff quotes the first leg minus the second")
        return IntercommoditySpreadPayoff(
            payoff_id=payoff_id, currency=self.definition.currency, primary_commodity_key=first.instrument_id,
            secondary_commodity_key=second.instrument_id, primary_ratio=abs(first.ratio),
            secondary_ratio=abs(second.ratio),
            primary_normalisation=leg_normalisation(self.definition, first) or LegNormalisationSpec(),
            secondary_normalisation=leg_normalisation(self.definition, second) or LegNormalisationSpec(),
            quantity=q, strike=k, description=self.definition.sign.quoted_as)


def intercommodity_spread(structure_id: str, legs: Sequence[tuple[FuturesInstrument, object]], *, price_unit: str,
                          buying_means: str, source: str, contracts: Sequence[int] | None = None,
                          factors: Mapping[str, tuple[Decimal, str]] | None = None,
                          settlement_currency: str | None = None, fx: Mapping[str, LegFx] | None = None,
                          precision: int = 34) -> Intercommodity:
    """A spread between different products. ``legs`` is (instrument, signed ratio) in quoted order.

    ``factors`` maps instrument ids to (factor, source) where a physical
    conversion is needed. Legs in another currency than
    ``settlement_currency`` need an entry in ``fx``.
    """
    legs = tuple(legs)
    if len({inst.product_id for inst, _ in legs}) != len(legs):
        raise FuturesValidationError("An intercommodity spread combines different products")
    factors = factors or {}
    built = []
    for index, (inst, ratio) in enumerate(legs):
        supplied = factors.get(str(inst.instrument_id))
        factor = price_factor(inst, price_unit, supplied=supplied[0] if supplied else None,
                              source=supplied[1] if supplied else "", precision=precision)
        built.append(StructureLeg(leg_id=f"leg{index + 1}", instrument=inst, ratio=Decimal(ratio),
                                  contracts=None if contracts is None else contracts[index], **leg_terms(factor, inst, fx)))
    definition = FuturesStructureDefinition(
        structure_id=structure_id, kind=StructureKind.INTERCOMMODITY, legs=tuple(built),
        settlement_currency=settlement_currency, precision=precision,
        sign=SignConvention(buying_means=buying_means, quoted_as=f"weighted legs in currency per {price_unit}",
                            source=source))
    return Intercommodity(definition=definition, price_unit=price_unit)
