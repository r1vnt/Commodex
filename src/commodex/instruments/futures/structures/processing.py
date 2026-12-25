"""Processing spreads: crack, crush, spark and dark.

Inputs and outputs are combined in one price unit. Crack and crush spreads
convert product prices to the input's unit exactly where the change is
purely one of unit (USD per gallon x 42 = USD per barrel). Spark and dark
spreads use a stated heat rate, which is a physical ratio and may be
fractional; their executable contract ratios are stated separately.

The buyer's side and the quotation are both stated: a 3-2-1 crack may be
bought as "buy 3 crude, sell 2 gasoline and 1 distillate" yet quoted as
products minus crude, per barrel of crude.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from ...payoffs.spread.crack import CrackSpreadPayoff
from ...payoffs.spread.crush import CrushSpreadPayoff
from ...payoffs.spread.dark import DarkSpreadPayoff
from ...payoffs.spread.processing import ProcessingInputLeg, ProcessingOutputLeg
from ...payoffs.spread.spark import SparkSpreadPayoff
from ..base import FuturesInstrument
from ..exceptions import FuturesValidationError
from ..types import exact_decimal
from .intercommodity import leg_terms, price_factor
from .multi_leg import (
    FuturesStructureDefinition,
    SignConvention,
    StructureKind,
    StructureLeg,
    leg_normalisation,
    payoff_scale,
)

__all__ = ["ProcessingSpread", "crack_spread", "crush_spread", "dark_spread", "spark_spread"]


@dataclass(frozen=True, slots=True, kw_only=True)
class ProcessingSpread:
    definition: FuturesStructureDefinition
    inputs: tuple[str, ...]  # leg ids
    outputs: tuple[str, ...]
    heat_rate: Decimal | None = None

    def to_payoff(self, payoff_id: str, *, quantity=1, strike=0, per_quote_unit: bool = False):
        """Outputs minus inputs, from the existing processing spread payoffs.

        ``per_quote_unit`` puts the payoff on the quoted price (for a 3-2-1
        crack, per barrel of crude) rather than on the undivided spread.
        """
        d = self.definition
        q, k = payoff_scale(d, quantity, strike, per_quote_unit)
        common = {"payoff_id": payoff_id, "currency": d.currency, "quantity": q, "strike": k,
                  "description": d.sign.quoted_as}

        def norm(leg):
            return leg_normalisation(d, leg)

        if d.kind in (StructureKind.CRACK, StructureKind.CRUSH):
            outs = tuple(ProcessingOutputLeg(leg_id=d.leg(i).leg_id, price_key=d.leg(i).instrument_id,
                                             yield_ratio=abs(d.leg(i).ratio), normalisation=norm(d.leg(i)))
                         for i in self.outputs)
            ins = tuple(ProcessingInputLeg(leg_id=d.leg(i).leg_id, price_key=d.leg(i).instrument_id,
                                           input_ratio=abs(d.leg(i).ratio), normalisation=norm(d.leg(i)))
                        for i in self.inputs)
            kind = CrackSpreadPayoff if d.kind is StructureKind.CRACK else CrushSpreadPayoff
            return kind(outputs=outs, inputs=ins, **common)
        power, fuel = d.leg(self.outputs[0]), d.leg(self.inputs[0])
        if d.kind is StructureKind.SPARK:
            return SparkSpreadPayoff(power_price_key=power.instrument_id, gas_price_key=fuel.instrument_id,
                                     heat_rate=self.heat_rate, power_normalisation=norm(power),
                                     gas_normalisation=norm(fuel), **common)
        return DarkSpreadPayoff(power_price_key=power.instrument_id, coal_price_key=fuel.instrument_id,
                                heat_rate=self.heat_rate, power_normalisation=norm(power),
                                coal_normalisation=norm(fuel), **common)


def _yield_spread(kind, structure_id, inputs, outputs, *, price_unit, buyer_buys, source, per_input_unit,
                  factors=None, settlement_currency=None, fx=None, precision=34):
    factors = factors or {}
    if buyer_buys not in ("inputs", "outputs"):
        raise FuturesValidationError("buyer_buys is 'inputs' or 'outputs'")
    buy_out = 1 if buyer_buys == "outputs" else -1
    legs, ins, outs = [], [], []
    for role, group, sign in (("in", inputs, -buy_out), ("out", outputs, buy_out)):
        for index, (inst, ratio) in enumerate(group, start=1):
            supplied = factors.get(str(inst.instrument_id))
            factor = price_factor(inst, price_unit, supplied=supplied[0] if supplied else None,
                                  source=supplied[1] if supplied else "", precision=precision)
            leg_id = f"{role}{index}"
            legs.append(StructureLeg(leg_id=leg_id, instrument=inst, ratio=sign * exact_decimal(ratio, "ratio"),
                                     **leg_terms(factor, inst, fx)))
            (ins if role == "in" else outs).append(leg_id)
    divisor = sum((abs(Decimal(r)) for _, r in inputs), Decimal(0)) if per_input_unit else Decimal(1)
    definition = FuturesStructureDefinition(
        structure_id=structure_id, kind=kind, legs=tuple(legs), settlement_currency=settlement_currency,
        precision=precision,
        sign=SignConvention(buying_means=f"buy the {buyer_buys}, sell the {'inputs' if buy_out > 0 else 'outputs'}",
                            quoted_as=f"outputs minus inputs in currency per {price_unit}"
                                      + (" of input" if per_input_unit else ""),
                            source=source, quote_sign=buy_out, quote_divisor=divisor))
    return ProcessingSpread(definition=definition, inputs=tuple(ins), outputs=tuple(outs))


def crack_spread(structure_id: str, *, crude: tuple[FuturesInstrument, int],
                 products: Sequence[tuple[FuturesInstrument, int]], buyer_buys: str, source: str,
                 price_unit: str = "bbl", per_barrel_of_crude: bool = True, factors=None,
                 settlement_currency: str | None = None, fx=None, precision: int = 34) -> ProcessingSpread:
    """A crack spread, e.g. 3-2-1: crude (instrument, 3), products [(gasoline, 2), (distillate, 1)]."""
    return _yield_spread(StructureKind.CRACK, structure_id, [crude], list(products), price_unit=price_unit,
                         buyer_buys=buyer_buys, source=source, per_input_unit=per_barrel_of_crude, factors=factors,
                         settlement_currency=settlement_currency, fx=fx, precision=precision)


def crush_spread(structure_id: str, *, oilseed: tuple[FuturesInstrument, object],
                 products: Sequence[tuple[FuturesInstrument, object]], buyer_buys: str, source: str,
                 price_unit: str, factors=None, settlement_currency: str | None = None, fx=None,
                 precision: int = 34) -> ProcessingSpread:
    """A crush spread: oilseed in, meal and oil out, converted to one price unit (yields may be fractional)."""
    return _yield_spread(StructureKind.CRUSH, structure_id, [oilseed], list(products), price_unit=price_unit,
                         buyer_buys=buyer_buys, source=source, per_input_unit=False, factors=factors,
                         settlement_currency=settlement_currency, fx=fx, precision=precision)


def _thermal(kind, structure_id, power, fuel, *, heat_rate, heat_rate_source, buyer_buys, source, contracts):
    heat_rate = exact_decimal(heat_rate, "heat_rate", positive=True, allow_zero=False)
    if not heat_rate_source.strip():
        raise FuturesValidationError("A heat rate names its source")
    if buyer_buys not in ("power", "fuel"):
        raise FuturesValidationError("buyer_buys is 'power' or 'fuel'")
    sign = 1 if buyer_buys == "power" else -1
    power_contracts, fuel_contracts = contracts if contracts is not None else (None, None)
    legs = (StructureLeg(leg_id="power", instrument=power, ratio=Decimal(sign),
                         contracts=None if power_contracts is None else sign * power_contracts),
            StructureLeg(leg_id="fuel", instrument=fuel, ratio=-sign * heat_rate,
                         contracts=None if fuel_contracts is None else -sign * fuel_contracts))
    definition = FuturesStructureDefinition(
        structure_id=structure_id, kind=kind, legs=legs,
        sign=SignConvention(buying_means=f"buy {buyer_buys}", source=source, quote_sign=sign,
                            quoted_as=f"power minus fuel at a heat rate of {heat_rate} ({heat_rate_source})"))
    return ProcessingSpread(definition=definition, inputs=("fuel",), outputs=("power",), heat_rate=heat_rate)


def spark_spread(structure_id: str, *, power: FuturesInstrument, gas: FuturesInstrument, heat_rate,
                 heat_rate_source: str, buyer_buys: str, source: str,
                 contracts: tuple[int, int] | None = None) -> ProcessingSpread:
    """Power minus heat rate x gas. ``contracts`` (power, gas) makes it executable in whole contracts."""
    return _thermal(StructureKind.SPARK, structure_id, power, gas, heat_rate=heat_rate,
                    heat_rate_source=heat_rate_source, buyer_buys=buyer_buys, source=source, contracts=contracts)


def dark_spread(structure_id: str, *, power: FuturesInstrument, coal: FuturesInstrument, heat_rate,
                heat_rate_source: str, buyer_buys: str, source: str,
                contracts: tuple[int, int] | None = None) -> ProcessingSpread:
    """Power minus heat rate x coal (coal priced per unit of thermal energy)."""
    return _thermal(StructureKind.DARK, structure_id, power, coal, heat_rate=heat_rate,
                    heat_rate_source=heat_rate_source, buyer_buys=buyer_buys, source=source, contracts=contracts)
