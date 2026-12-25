"""Market data a later pricing engine needs, declared but never fetched or calculated.

A curve must say whether it holds futures prices or forward prices: the two
differ when interest rates move with the underlying, so a futures valuation
cannot silently read a forward curve.

The cost-of-carry relation ``F(t,T) = S_t · exp((r + u − y)(T − t))``
(financing rate r, storage cost u, convenience yield y) fits storable
commodities only. ``carry_model_requirements`` lists its inputs for a
storable contract and refuses a non-storable one such as electricity,
which needs another model. Nothing here evaluates the relation.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from ..base import FuturesInstrument
from ..enums import VariationTreatment
from ..exceptions import FuturesValidationError

__all__ = [
    "CurveDeclaration",
    "CurveKind",
    "CurveRole",
    "MarketDataRequirement",
    "carry_model_requirements",
    "market_data_requirements",
]

# Units that measure delivered power or energy over time: never storable for the carry relation.
_POWER_UNITS = frozenset({"mw", "mwh", "kw", "kwh", "gw", "gwh"})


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
            raise FuturesValidationError("A curve names itself, its commodity and its currency")
        object.__setattr__(self, "kind", CurveKind(self.kind))

    @property
    def futures_equivalent(self) -> bool:
        """Holds futures prices, or forward prices with a stated convexity adjustment."""
        return self.kind is CurveKind.FUTURES_PRICES or bool(self.convexity_adjustment)


@dataclass(frozen=True, slots=True, kw_only=True)
class MarketDataRequirement:
    requirement_id: str
    subject_id: str
    role: str  # a price field, a curve role or a carry input
    description: str
    required: bool = True


def market_data_requirements(instrument: FuturesInstrument, *, valuation_currency: str | None = None,
                             curve_id: str | None = None) -> tuple[MarketDataRequirement, ...]:
    """What valuing a holding in ``instrument`` needs, by its variation treatment.

    Settled-to-market: the last daily settlement and a comparable futures
    price; the move since that settlement is paid at the next variation
    payment, so discounting is optional. Collateralised-to-market: the gain
    since entry stays open until final settlement and is discounted with the
    collateral curve, which is required.
    """
    iid = str(instrument.instrument_id)
    treatment = instrument.settlement_terms.variation
    items = [
        MarketDataRequirement(requirement_id=f"{iid}:md:daily_settlement", subject_id=iid, role="daily_settlement",
                              description="the last official settlement price: the reference variation was paid to"),
        MarketDataRequirement(requirement_id=f"{iid}:md:futures_price", subject_id=curve_id or iid,
                              role=CurveRole.PRICE.value,
                              description="the current price of this contract, or a futures-price curve point for "
                                          "its delivery period (a forward curve needs a convexity adjustment)"),
        MarketDataRequirement(requirement_id=f"{iid}:md:discount", subject_id=iid, role=CurveRole.DISCOUNT.value,
                              required=treatment is VariationTreatment.COLLATERALISED_TO_MARKET,
                              description="collateral discounting to final settlement"
                              if treatment is VariationTreatment.COLLATERALISED_TO_MARKET
                              else "discounting of the unsettled move to the next variation payment (optional)"),
    ]
    currency = instrument.economics.currency
    if valuation_currency is not None and valuation_currency.upper() != currency:
        items.append(MarketDataRequirement(
            requirement_id=f"{iid}:md:fx", subject_id=f"{currency}/{valuation_currency.upper()}",
            role=CurveRole.FX.value, description=f"conversion from {currency} to {valuation_currency.upper()}"))
    return tuple(items)


def carry_model_requirements(instrument: FuturesInstrument, *, storable: bool, basis: str
                             ) -> tuple[MarketDataRequirement, ...]:
    """Inputs of the cost-of-carry relation for a storable contract.

    ``storable`` and ``basis`` (why the commodity counts as storable) are
    the caller's declaration. Contracts sized in power or energy-over-time
    units are refused whatever is declared.
    """
    iid = str(instrument.instrument_id)
    unit = (instrument.economics.size_unit or "").strip().lower()
    if not storable or unit in _POWER_UNITS:
        raise FuturesValidationError(
            f"Cost of carry fits storable commodities only; {iid} (sized in {instrument.economics.size_unit}) "
            "needs another model")
    if not basis:
        raise FuturesValidationError("State why the commodity counts as storable")
    roles = (("spot", "S_t: the spot price of the deliverable commodity"),
             ("financing_rate", "r: the financing rate to the contract's delivery"),
             ("storage_cost", "u: storage cost as a continuous rate"),
             ("convenience_yield", "y: convenience yield as a continuous rate"),
             ("time_to_delivery", "T − t: year fraction to delivery under a stated day count"))
    return tuple(MarketDataRequirement(requirement_id=f"{iid}:carry:{role}", subject_id=iid, role=role,
                                       description=f"{text} (storable: {basis})") for role, text in roles)
