"""General composition of futures legs into a structure, with a stated sign convention.

A :class:`FuturesStructureDefinition` combines listed contracts with signed
ratios. A positive ratio is a leg bought when the structure is bought; a
negative ratio is a leg sold. Every structure states its sign convention,
because venues differ on which leg is bought and on how the spread is
quoted.

Two kinds of ratio are kept apart:

* ``ratio``: the exact economic ratio, which may be fractional for analysis
  (a 7.5 MMBtu/MWh heat rate);
* ``contracts``: whole contracts for an executable strategy.

A structure is executable only when every leg has whole contracts; it then
yields a :class:`~commodex.instruments.futures.base.FuturesStrategy` for
execution through ``trading.spread_executions``. Executing a structure,
including a listed spread, creates outright trades in each leg and no
separate holding: each leg keeps its own settlement chain, margin records
and expiry. Payoffs come from the existing spread payoff classes.

The general spread *instrument* belongs to the future ``spreads/`` family;
this module only composes listed futures.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal, localcontext
from enum import StrEnum

from ...payoffs.spread.base import SpreadLegSpec
from ...payoffs.spread.multi_leg import MultiLegSpreadPayoff
from ...payoffs.spread.normalisation import LegNormalisationSpec
from ..base import FuturesInstrument, FuturesStrategy, StrategyLeg
from ..enums import FuturesStructure
from ..exceptions import FuturesValidationError, InvalidFuturesStrategyError
from ..expiry.dates import contract_dates
from ..positions.ledger import PositionLedger
from ..trading.spread_executions import LegAllocation, SpreadExecution
from ..types import exact_decimal

__all__ = [
    "FuturesStructureDefinition",
    "LegFx",
    "SignConvention",
    "StructureKind",
    "StructureLeg",
    "book_structure_execution",
    "leg_normalisation",
    "payoff_scale",
]


class StructureKind(StrEnum):
    CALENDAR = "calendar"
    BUTTERFLY = "butterfly"
    CONDOR = "condor"
    STRIP = "strip"
    INTERCOMMODITY = "intercommodity"
    CRACK = "crack"
    CRUSH = "crush"
    SPARK = "spark"
    DARK = "dark"
    LOCATION = "location"
    QUALITY = "quality"
    MULTI_LEG = "multi_leg"


GUARD_DIGITS = 6  # extra digits carried through payoff scaling and evaluation


@dataclass(frozen=True, slots=True, kw_only=True)
class SignConvention:
    """How the structure is bought and quoted, and who says so.

    ``buying_means`` describes the legs bought when the structure is bought
    ("buy the near month, sell the deferred"). The structure's value is the
    sum of ratio x factor x price; the quoted price is ``quote_sign`` times
    that, divided by ``quote_divisor`` (for example a 3-2-1 crack quoted
    per barrel of crude: divisor 3).
    """

    buying_means: str
    quoted_as: str  # "near minus deferred", "products minus crude, per barrel of crude"
    source: str  # the venue rulebook or agreement stating it
    quote_sign: int = 1
    quote_divisor: Decimal = Decimal(1)

    def __post_init__(self):
        for name in ("buying_means", "quoted_as", "source"):
            if not getattr(self, name).strip():
                raise FuturesValidationError(f"A sign convention states {name}")
        if self.quote_sign not in (1, -1):
            raise FuturesValidationError("quote_sign is 1 or -1")
        object.__setattr__(self, "quote_divisor", exact_decimal(self.quote_divisor, "quote_divisor", positive=True,
                                                                allow_zero=False))


@dataclass(frozen=True, slots=True, kw_only=True)
class LegFx:
    """How a leg in another currency converts into the structure's currency.

    ``rate`` is a fixed rate (structure currency per unit of the leg's
    currency); ``reference`` names a price key supplying that rate at
    valuation. Give exactly one, with its source.
    """

    source: str
    rate: Decimal | None = None
    reference: str | None = None

    def leg_fields(self) -> dict:
        return {"fx_rate": self.rate, "fx_reference": self.reference, "fx_source": self.source}


@dataclass(frozen=True, slots=True, kw_only=True)
class StructureLeg:
    leg_id: str
    instrument: FuturesInstrument
    ratio: Decimal  # signed exact ratio: + bought, - sold, when the structure is bought
    contracts: int | None = None  # signed whole contracts for execution; defaults to a whole ratio
    price_factor: Decimal = Decimal(1)  # converts the quoted price into the structure's price unit
    factor_source: str = ""  # required when price_factor is not 1
    factor_exact: bool = True  # False: the unit factor has no finite decimal form and is rounded
    fx_rate: Decimal | None = None  # structure currency per unit of this leg's currency, fixed
    fx_reference: str | None = None  # or a price key supplying that rate at valuation
    fx_source: str = ""

    def __post_init__(self):
        if not self.leg_id.strip():
            raise FuturesValidationError("leg_id is required")
        if not isinstance(self.instrument, FuturesInstrument):
            raise FuturesValidationError("A structure leg is a listed FuturesInstrument")
        object.__setattr__(self, "ratio", exact_decimal(self.ratio, "ratio"))
        if self.ratio == 0:
            raise FuturesValidationError(f"Leg {self.leg_id} has a zero ratio")
        object.__setattr__(self, "price_factor", exact_decimal(self.price_factor, "price_factor", positive=True,
                                                               allow_zero=False))
        if self.price_factor != 1 and not self.factor_source.strip():
            raise FuturesValidationError(f"Leg {self.leg_id}: a price factor names its source")
        if self.contracts is None and self.ratio == self.ratio.to_integral_value():
            object.__setattr__(self, "contracts", int(self.ratio))
        if self.fx_rate is not None:
            object.__setattr__(self, "fx_rate", exact_decimal(self.fx_rate, "fx_rate", positive=True,
                                                              allow_zero=False))
        if self.fx_rate is not None and self.fx_reference is not None:
            raise FuturesValidationError(f"Leg {self.leg_id}: give a fixed FX rate or an FX reference, not both")
        if (self.fx_rate is not None or self.fx_reference is not None) and not self.fx_source.strip():
            raise FuturesValidationError(f"Leg {self.leg_id}: an FX conversion names its source")
        if self.contracts is not None:
            if type(self.contracts) is not int or self.contracts == 0:
                raise FuturesValidationError(f"Leg {self.leg_id}: contracts is a non-zero whole number")
            if (self.contracts > 0) != (self.ratio > 0):
                raise FuturesValidationError(f"Leg {self.leg_id}: contracts and ratio point the same way")

    @property
    def instrument_id(self) -> str:
        return str(self.instrument.instrument_id)

    @property
    def coefficient(self) -> Decimal:
        return self.ratio * self.price_factor

    @property
    def converts_currency(self) -> bool:
        return self.fx_rate is not None or self.fx_reference is not None


@dataclass(frozen=True, slots=True, kw_only=True)
class FuturesStructureDefinition:
    structure_id: str
    kind: StructureKind
    legs: tuple[StructureLeg, ...]
    sign: SignConvention
    listed_spread_id: str | None = None  # a venue-listed spread that creates outright legs on execution
    settlement_currency: str | None = None  # required when legs settle in different currencies
    precision: int = 34  # significant digits for inexact factors, FX conversion and per-unit payoffs
    description: str = ""

    def __post_init__(self):
        if not self.structure_id.strip():
            raise FuturesValidationError("structure_id is required")
        object.__setattr__(self, "kind", StructureKind(self.kind))
        legs = tuple(self.legs)
        object.__setattr__(self, "legs", legs)
        if len(legs) < 2:
            raise FuturesValidationError("A structure has at least two legs")
        if len({leg.leg_id for leg in legs}) != len(legs):
            raise FuturesValidationError("Leg ids are unique within a structure")
        if len({leg.instrument_id for leg in legs}) != len(legs):
            raise FuturesValidationError("Each listed contract appears once in a structure")
        if not isinstance(self.sign, SignConvention):
            raise FuturesValidationError("Every structure states its SignConvention")
        currencies = {leg.instrument.economics.currency for leg in legs}
        target = self.settlement_currency
        if target is None:
            if len(currencies) != 1:
                raise FuturesValidationError(
                    f"Legs settle in different currencies ({', '.join(sorted(currencies))}); state the structure's "
                    "settlement_currency and an FX conversion on each leg in another currency")
            target = next(iter(currencies))
            object.__setattr__(self, "settlement_currency", target)
        for leg in legs:
            own = leg.instrument.economics.currency
            if own != target and not leg.converts_currency:
                raise FuturesValidationError(f"Leg {leg.leg_id} settles in {own}; state its FX conversion to {target}")
            if own == target and leg.converts_currency:
                raise FuturesValidationError(f"Leg {leg.leg_id} already settles in {target}; remove its FX conversion")

    # ------------------------------------------------------------------ values

    @property
    def currency(self) -> str:
        return self.settlement_currency

    @property
    def exact(self) -> bool:
        """False when any leg's unit factor had to be rounded."""
        return all(leg.factor_exact for leg in self.legs)

    def _fx(self, prices: Mapping, leg: StructureLeg) -> Decimal:
        if leg.fx_rate is not None:
            return leg.fx_rate
        if leg.fx_reference is None:
            return Decimal(1)
        if leg.fx_reference not in prices:
            raise FuturesValidationError(f"No FX rate {leg.fx_reference} for leg {leg.leg_id}")
        rate = exact_decimal(prices[leg.fx_reference], leg.fx_reference, positive=True, allow_zero=False)
        return rate

    def leg(self, leg_id: str) -> StructureLeg:
        for leg in self.legs:
            if leg.leg_id == leg_id:
                return leg
        raise KeyError(leg_id)

    def _price(self, prices: Mapping, leg: StructureLeg) -> Decimal:
        for key in (leg.instrument_id, leg.leg_id):
            if key in prices:
                return exact_decimal(prices[key], f"price of {key}")
        raise FuturesValidationError(f"No price for leg {leg.leg_id} ({leg.instrument_id})")

    def value(self, prices: Mapping) -> Decimal:
        """Sum of ratio x factor x FX x price, from the buyer's side: it rises when the bought legs gain."""
        with localcontext() as ctx:
            ctx.prec = self.precision
            return sum((leg.coefficient * self._fx(prices, leg) * self._price(prices, leg) for leg in self.legs),
                       Decimal(0))

    def quoted(self, prices: Mapping) -> Decimal:
        """The price as the venue quotes it, under the stated sign convention."""
        with localcontext() as ctx:
            ctx.prec = self.precision
            return self.sign.quote_sign * self.value(prices) / self.sign.quote_divisor

    # ------------------------------------------------------------------ execution

    @property
    def executable(self) -> bool:
        return all(leg.contracts is not None for leg in self.legs)

    def strategy(self) -> FuturesStrategy:
        """The executable package: whole contracts per leg."""
        missing = [leg.leg_id for leg in self.legs if leg.contracts is None]
        if missing:
            raise InvalidFuturesStrategyError(f"Legs {', '.join(missing)} have fractional ratios and no whole-contract "
                                              "ratio; the structure is for analysis only")
        legs = tuple(StrategyLeg(instrument=leg.instrument, ratio=leg.contracts) for leg in self.legs)
        if len(legs) == 2 and legs[0].ratio * legs[1].ratio < 0:
            shape = FuturesStructure.SPREAD
        elif self.kind is StructureKind.STRIP and len({leg.ratio for leg in legs}) == 1:
            shape = FuturesStructure.STRIP
        else:
            shape = FuturesStructure.MULTI_LEG
        return FuturesStrategy(strategy_id=self.listed_spread_id or self.structure_id, structure=shape, legs=legs,
                               description=f"{self.kind.value}: {self.sign.buying_means}")

    def leg_expiries(self) -> dict[str, date | None]:
        """Each leg's own last trading day: legs expire separately."""
        return {leg.leg_id: contract_dates(leg.instrument).last_trade for leg in self.legs}

    # ------------------------------------------------------------------ payoff

    def evaluate_payoff(self, payoff, prices: Mapping):
        """Evaluate ``payoff`` with guard digits, then round its value to the structure's precision.

        This makes a payoff from :meth:`to_payoff` agree with :meth:`quoted`
        to every stated digit, including when the quote divisor does not
        terminate (an average over 6 contracts).
        """
        with localcontext() as ctx:
            ctx.prec = self.precision + GUARD_DIGITS
            result = payoff.evaluate(prices)
        if result.value is None:
            return result
        with localcontext() as ctx:
            ctx.prec = self.precision
            return replace(result, value=+result.value)

    def payoff_legs(self) -> tuple[SpreadLegSpec, ...]:
        return tuple(SpreadLegSpec(
            leg_id=leg.leg_id, price_key=leg.instrument_id, coefficient=self.sign.quote_sign * leg.ratio,
            normalisation=leg_normalisation(self, leg)) for leg in self.legs)

    def to_payoff(self, payoff_id: str, *, quantity=1, strike=0, per_quote_unit: bool = False):
        """A payoff on the quoted spread, from the existing spread payoffs.

        By default the payoff is on the spread before the quote divisor
        (quantity x (S - K)); with ``per_quote_unit`` it is on the quoted
        price itself, with ``strike`` in quoted units. The specific builders
        return the matching specific payoff class; the general composition
        uses :class:`MultiLegSpreadPayoff`.
        """
        q, k = payoff_scale(self, quantity, strike, per_quote_unit)
        return MultiLegSpreadPayoff(payoff_id=payoff_id, currency=self.currency, legs=self.payoff_legs(),
                                    quantity=q, strike=k, description=f"{self.structure_id}: {self.sign.quoted_as}")


def leg_normalisation(definition: FuturesStructureDefinition, leg: StructureLeg) -> LegNormalisationSpec | None:
    """The payoff normalisation for ``leg``: its price factor and any FX conversion."""
    if leg.price_factor == 1 and not leg.converts_currency:
        return None
    if not leg.converts_currency:
        return LegNormalisationSpec(quotation_factor=leg.price_factor)
    return LegNormalisationSpec(quotation_factor=leg.price_factor, source_currency=leg.instrument.economics.currency,
                                target_currency=definition.currency, fixed_fx_rate=leg.fx_rate,
                                fx_reference=leg.fx_reference)


def payoff_scale(definition: FuturesStructureDefinition, quantity, strike, per_quote_unit: bool):
    """(quantity, strike) for a payoff on the undivided spread; per quote unit, Q/d on (S - K x d)."""
    quantity, strike = exact_decimal(quantity, "quantity"), exact_decimal(strike, "strike")
    if not per_quote_unit or definition.sign.quote_divisor == 1:
        return quantity, strike
    divisor = definition.sign.quote_divisor
    with localcontext() as ctx:
        ctx.prec = definition.precision + GUARD_DIGITS  # rounded to the stated precision on evaluation
        return quantity / divisor, strike * divisor


def book_structure_execution(ledger: PositionLedger, execution: SpreadExecution, allocation: LegAllocation, *,
                             recorded_at=None) -> PositionLedger:
    """Book an executed structure as outright trades in each leg. No package holding is created."""
    for trade in execution.leg_trades(allocation):
        ledger = ledger.record_trade(trade, recorded_at=recorded_at)
    return ledger
