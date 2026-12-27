"""Processing swaps: crack, crush, spark and dark spreads, with input and output legs.

A processing swap needs a quantity for every leg. The reference leg (power
for a spark spread, crude for a crack, soybeans for a crush) carries the
contract volume; every other leg's volume is that volume times its stated
conversion ratio, in its own unit. For a spark spread the gas volume is the
power volume times the heat rate:

    C = Q_power x (P_power - HR x P_gas - K)

1,000 MWh, power $60.00, gas $5.00, heat rate 8.0 MMBtu/MWh, fixed spread
$15.00: power leg $60,000, gas leg 8,000 MMBtu x $5.00 = $40,000, fixed leg
$15,000, settlement $5,000 to the spread holder.

The spread holder receives the output legs and pays the input legs and the
fixed spread. Each leg settles on its own; the payment engine nets them.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from fractions import Fraction

from ...base.parties import PartyRole
from ...base.references import BenchmarkReference
from ...observables.types import CommodityReference
from ..base import SwapInstrument
from ..contracts.common import build_leg, build_swap
from ..enums import QuantityKind
from ..exceptions import InvalidSwapContractError
from ..legs.fixed import fixed_rule
from ..legs.floating import floating_rule
from ..types import LegQuantityRule, LegRounding, LegSchedule

__all__ = [
    "FIXED_SPREAD_LEG",
    "ProcessingComponent",
    "crack_spread_swap",
    "crush_spread_swap",
    "dark_spread_swap",
    "leg_commodity",
    "processing_swap",
    "scaled_quantity",
    "spark_spread_swap",
]

FIXED_SPREAD_LEG = "FIXED_SPREAD"


def leg_commodity(benchmark: BenchmarkReference, given=None, *, leg_id: str):
    """The leg's commodity: ``given``, else the benchmark's commodity id. Never guessed."""
    if given is not None:
        return given
    if benchmark.commodity_id is not None:
        return CommodityReference(commodity_id=str(benchmark.commodity_id))
    raise InvalidSwapContractError(f"Name the commodity of leg {leg_id}: its benchmark "
                                   f"{benchmark.benchmark_id} does not say")


@dataclass(frozen=True, slots=True, kw_only=True)
class ProcessingComponent:
    """One commodity leg: its benchmark, unit, and volume per unit of reference volume.

    ``ratio`` is exact and contractual: a heat rate ("8.0" MMBtu per MWh), a
    crack ratio ("2/3" bbl of gasoline per bbl of crude in a 3-2-1), or a
    crush yield. Every scaled volume must come out exact. The reference
    component has ratio 1.
    """

    leg_id: str
    benchmark: BenchmarkReference
    unit: str
    ratio: Fraction = Fraction(1)
    output: bool = True  # the spread holder receives outputs and pays inputs
    averaging: str | None = "arithmetic_mean"
    price_unit: str | None = None  # e.g. "USD/gal" when the leg quotes per gallon; defaults to the leg unit
    commodity: CommodityReference | None = None  # defaults to the benchmark's commodity
    conversion_factors: tuple = ()  # stated PhysicalFactors, e.g. barrels per tonne for a leg priced per tonne

    def __post_init__(self):
        object.__setattr__(self, "conversion_factors", tuple(self.conversion_factors))
        if isinstance(self.ratio, (bool, float)):
            raise InvalidSwapContractError("A conversion ratio is exact; state it as a Decimal, string or Fraction")
        object.__setattr__(self, "ratio", Fraction(str(self.ratio)) if not isinstance(self.ratio, Fraction)
                           else self.ratio)
        if self.ratio <= 0:
            raise InvalidSwapContractError(f"The ratio of {self.leg_id} must be positive")


def _times(value: Decimal | None, ratio: Fraction, what: str) -> Decimal | None:
    if value is None:
        return None
    exact = Fraction(value) * ratio
    result = Decimal(exact.numerator) / Decimal(exact.denominator)
    if Fraction(result) != exact:
        raise InvalidSwapContractError(f"{value} x {ratio} is not an exact {what}; state a volume that divides evenly")
    return result


def scaled_quantity(rule: LegQuantityRule, ratio: Fraction | Decimal | str, unit: str) -> LegQuantityRule:
    """``rule``'s volume times ``ratio``, in ``unit``: every period, rate or scheduled volume, exactly."""
    ratio = ratio if isinstance(ratio, Fraction) else Fraction(str(ratio))
    if rule.kind is QuantityKind.PRODUCTION_LINKED:
        raise InvalidSwapContractError(
            "A production-linked reference volume cannot be scaled into other legs; give each leg its own "
            "reported volume")
    if rule.kind is QuantityKind.NOTIONAL:
        raise InvalidSwapContractError("A processing leg has a physical volume, not a money notional")
    schedule = tuple(replace(v, quantity=_times(v.quantity, ratio, "volume"), rate=_times(v.rate, ratio, "rate"))
                     for v in rule.schedule)
    return replace(rule, unit=unit, quantity=_times(rule.quantity, ratio, "volume"),
                   rate=_times(rule.rate, ratio, "rate"), schedule=schedule)


def processing_swap(*, instrument_id: str, specification, trade_date: date, effective_date: date,
                    termination_date: date, reference_quantity: LegQuantityRule,
                    components: Sequence[ProcessingComponent], fixed_spread, currency: str,
                    schedule: LegSchedule, common_pricing, commodity: CommodityReference | None = None,
                    spread_holder=PartyRole.RECEIVER, counterparty=PartyRole.PAYER,
                    rounding: LegRounding | None = None, **options) -> SwapInstrument:
    """A processing swap from its commodity legs and the fixed spread on the reference volume.

    The fixed spread is stated per unit of reference volume (e.g. $/MWh) and
    is paid by the spread holder; a negative spread is paid to it. Each leg
    names its own commodity; ``commodity`` is the fixed spread leg's, and
    defaults to the reference component's (ratio 1, in the reference unit).
    ``common_pricing`` is required: the legs average different benchmarks.
    """
    components = tuple(components)
    if len(components) < 2:
        raise InvalidSwapContractError("A processing swap has at least one input and one output")
    if not any(c.output for c in components) or all(c.output for c in components):
        raise InvalidSwapContractError("A processing swap has both input and output legs")
    if len({c.leg_id for c in components} | {FIXED_SPREAD_LEG}) != len(components) + 1:
        raise InvalidSwapContractError("Leg ids must be unique and differ from the fixed spread leg")
    if common_pricing is None:
        raise InvalidSwapContractError("State whether the legs price on common days (a required term)")
    holder, other = PartyRole(spread_holder), PartyRole(counterparty)
    legs = []
    for c in components:
        payer, receiver = (other, holder) if c.output else (holder, other)
        rule = floating_rule(currency=currency, benchmarks=[c.benchmark], averaging=c.averaging,
                             unit=c.price_unit or c.unit, conversion_factors=c.conversion_factors)
        legs.append(build_leg(leg_id=c.leg_id, payer=payer, receiver=receiver, rule=rule,
                              quantity_rule=scaled_quantity(reference_quantity, c.ratio, c.unit), schedule=schedule,
                              currency=currency, commodity=leg_commodity(c.benchmark, c.commodity, leg_id=c.leg_id),
                              rounding=rounding,
                              description=f"{'output' if c.output else 'input'}, {c.ratio} {c.unit} per "
                                          f"{reference_quantity.unit}"))
    if commodity is None:
        reference = next((c for c in components if c.ratio == 1 and c.unit == reference_quantity.unit), components[0])
        commodity = leg_commodity(reference.benchmark, reference.commodity, leg_id=FIXED_SPREAD_LEG)
    spread = Decimal(str(fixed_spread))
    payer, receiver = (holder, other) if spread >= 0 else (other, holder)
    legs.append(build_leg(leg_id=FIXED_SPREAD_LEG, payer=payer, receiver=receiver,
                          rule=fixed_rule(currency=currency, price=abs(spread), unit=reference_quantity.unit),
                          quantity_rule=reference_quantity, schedule=schedule, currency=currency,
                          commodity=commodity, rounding=rounding, description="fixed spread on the reference volume"))
    return build_swap(instrument_id=instrument_id, specification=specification, trade_date=trade_date,
                      effective_date=effective_date, termination_date=termination_date, legs=legs, options=options,
                      common_pricing=common_pricing)


def spark_spread_swap(*, power: BenchmarkReference, gas: BenchmarkReference, heat_rate, power_quantity:
                      LegQuantityRule, gas_unit: str = "MMBtu", **terms) -> SwapInstrument:
    """Power out, gas in: gas volume = power volume x heat rate (e.g. 8.0 MMBtu/MWh)."""
    return processing_swap(reference_quantity=power_quantity, components=(
        ProcessingComponent(leg_id="POWER", benchmark=power, unit=power_quantity.unit),
        ProcessingComponent(leg_id="GAS", benchmark=gas, unit=gas_unit, ratio=heat_rate, output=False)), **terms)


def dark_spread_swap(*, power: BenchmarkReference, coal: BenchmarkReference, coal_per_mwh, power_quantity:
                     LegQuantityRule, coal_unit: str = "t", **terms) -> SwapInstrument:
    """Power out, coal in: coal volume = power volume x the stated tonnes per MWh."""
    return processing_swap(reference_quantity=power_quantity, components=(
        ProcessingComponent(leg_id="POWER", benchmark=power, unit=power_quantity.unit),
        ProcessingComponent(leg_id="COAL", benchmark=coal, unit=coal_unit, ratio=coal_per_mwh, output=False)),
        **terms)


def crack_spread_swap(*, crude: BenchmarkReference, products: Sequence[ProcessingComponent],
                      crude_quantity: LegQuantityRule, **terms) -> SwapInstrument:
    """Crude in, products out. For a 3-2-1 crack on 3 bbl of crude, gasoline 2/3 and distillate 1/3 per bbl.

    Products quoted per gallon keep their volume in barrels and state
    ``price_unit="USD/gal"``; the leg converts at 42 gal/bbl, a plain unit
    conversion, so no factor needs stating.
    """
    products = tuple(products)
    if not products or not all(p.output for p in products):
        raise InvalidSwapContractError("A crack spread's products are outputs")
    return processing_swap(reference_quantity=crude_quantity, components=(
        ProcessingComponent(leg_id="CRUDE", benchmark=crude, unit=crude_quantity.unit, output=False), *products),
        **terms)


def crush_spread_swap(*, soybeans: BenchmarkReference, meal: ProcessingComponent, oil: ProcessingComponent,
                      soybean_quantity: LegQuantityRule, **terms) -> SwapInstrument:
    """Soybeans in, meal and oil out, at the stated yields per bushel."""
    if not (meal.output and oil.output):
        raise InvalidSwapContractError("Meal and oil are outputs of a crush")
    return processing_swap(reference_quantity=soybean_quantity, components=(
        ProcessingComponent(leg_id="SOYBEANS", benchmark=soybeans, unit=soybean_quantity.unit, output=False),
        meal, oil), **terms)
