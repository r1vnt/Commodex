"""Valuation inputs for a holding: what a later pricing engine values, and against which price.

Commodex calculates no fair value. This module states the amount at stake
and the dates a pricing engine needs:

* settled-to-market: variation already paid is realised and gone; the
  holding is worth only the move since its last settlement,
  ``contracts × multiplier × (F_market − F_last settlement)``, paid at the
  next variation payment. The gain since entry is never discounted again.
* collateralised-to-market: variation is collateral; the whole gain since
  entry (collateral already exchanged plus the unsettled move) stays open
  until final settlement, where a pricing engine discounts it.

A market price from a curve must come from a futures-price curve, or a
forward curve with a stated convexity adjustment.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from ..base import FuturesHolding
from ..enums import VariationTreatment
from ..exceptions import FuturesValidationError
from ..expiry.dates import contract_dates
from ..settlement.prices import SettlementPrice
from ..types import exact_decimal
from .prices import FuturesPrice, FuturesPriceField, FuturesPriceSet
from .requirements import CurveDeclaration

__all__ = ["CurvePoint", "ValuationInputs", "valuation_inputs"]


@dataclass(frozen=True, slots=True, kw_only=True)
class CurvePoint:
    """A supplied curve value for one contract's delivery period."""

    curve: CurveDeclaration
    instrument_id: str
    value: Decimal
    as_of: datetime
    received_at: datetime

    def __post_init__(self):
        if not isinstance(self.curve, CurveDeclaration):
            raise FuturesValidationError("A curve point belongs to a declared curve")
        object.__setattr__(self, "value", exact_decimal(self.value, "value"))
        for name in ("as_of", "received_at"):
            value = getattr(self, name)
            if not isinstance(value, datetime) or value.utcoffset() is None:
                raise FuturesValidationError(f"{name} must be a timezone-aware datetime")


_MARKET_FIELDS = (FuturesPriceField.LAST_PRICE, FuturesPriceField.DAILY_SETTLEMENT)


@dataclass(frozen=True, slots=True, kw_only=True)
class ValuationInputs:
    instrument_id: str
    account_id: str
    as_of: datetime
    known_at: datetime
    net_contracts: int
    multiplier: Decimal
    currency: str
    treatment: VariationTreatment
    last_settlement: SettlementPrice | None
    market_price: Decimal | None
    market_source: str  # "last_price", "daily_settlement" or "curve:<id>"
    variation_exchanged: Decimal  # paid or received to date: realised (STM) or collateral (CTM)
    unsettled_move: Decimal | None  # contracts × multiplier × (market − last settlement)
    amount_at_stake: Decimal | None  # STM: the unsettled move; CTM: collateral exchanged + unsettled move
    discount_to: date | None  # STM: next variation payment; CTM: final settlement payment
    diagnostics: tuple[str, ...] = ()

    @property
    def complete(self) -> bool:
        return self.amount_at_stake is not None


def _market(instrument_id, market, known_at, fields=(), on=None):
    if market is None:
        return None, "", ()
    if isinstance(market, FuturesPriceSet):
        for field in fields:
            price = market.get(instrument_id, field, known_at=known_at, on=on)
            if price is not None:
                return _market(instrument_id, price, known_at)
        wanted = ", ".join(FuturesPriceField(f).value for f in fields)
        return None, "", (f"the price set has no {wanted} for the contract at the cutoff",)
    if isinstance(market, CurvePoint):
        if market.instrument_id != instrument_id:
            raise FuturesValidationError(f"The curve point is for {market.instrument_id}, not {instrument_id}")
        if not market.curve.futures_equivalent:
            raise FuturesValidationError(
                f"Curve {market.curve.curve_id} holds forward prices; a futures holding needs futures prices or a "
                "stated convexity adjustment")
        if market.received_at > known_at:
            return None, f"curve:{market.curve.curve_id}", ("the curve point was received after the cutoff",)
        return market.value, f"curve:{market.curve.curve_id}", ()
    if isinstance(market, FuturesPrice):
        if market.subject_id != instrument_id:
            raise FuturesValidationError(f"The price is for {market.subject_id}, not {instrument_id}")
        if market.field not in _MARKET_FIELDS:
            raise FuturesValidationError(f"A {market.field.value} is not a current market price of the contract")
        if market.received_at > known_at:
            return None, market.field.value, ("the market price was received after the cutoff",)
        return market.value, market.field.value, ()
    raise FuturesValidationError("market_price is a FuturesPrice or a CurvePoint")


def valuation_inputs(holding: FuturesHolding, context, inputs=None, *, market_price=None,
                     market_fields=(FuturesPriceField.LAST_PRICE,)) -> ValuationInputs:
    """The amount a pricing engine values for ``holding`` at the context's evaluated time.

    ``market_price`` is a supplied price, a curve point, or a
    ``FuturesPriceSet`` searched for ``market_fields`` in the order given
    (the last traded price by default). A field not listed is never used.
    """
    market_fields = tuple(FuturesPriceField(f) for f in market_fields)
    if any(f not in _MARKET_FIELDS for f in market_fields):
        raise FuturesValidationError("market_fields are last_price and daily_settlement only")
    from ..generation.cashflows import resolve_holding_future

    resolved = resolve_holding_future(holding, context, inputs)
    instrument = holding.instrument
    iid = str(instrument.instrument_id)
    treatment = instrument.settlement_terms.variation
    economics = instrument.economics
    settlement = resolved.settlement
    chain = settlement.chain
    exchanged = chain.total_paid if chain is not None else Decimal(0)
    last = settlement.latest_price
    market, source, notes = _market(iid, market_price, context.cutoff, market_fields, context.effective_at.date())
    notes = list(notes)
    net = resolved.holding.net_contracts if resolved.holding is not None else 0
    move = None
    if market is not None and last is not None:
        move = Decimal(net) * economics.multiplier * (market - last.price)
    elif last is None:
        notes.append("no settlement price is known: the move since settlement cannot be measured")
    if treatment is VariationTreatment.SETTLED_TO_MARKET:
        stake = move
        later = [s.payment_date for s in (inputs.sessions if inputs is not None else ())
                 if s.payment_date is not None and (last is None or s.session > last.session)]
        discount_to = min(later) if later else None
    else:
        stake = None if move is None else exchanged + move
        dates = contract_dates(instrument, strict=False)
        discount_to = dates.final_payment or instrument.final_settlement_date
    return ValuationInputs(instrument_id=iid, account_id=str(holding.account_id), as_of=context.effective_at,
                           known_at=context.cutoff, net_contracts=net, multiplier=economics.multiplier,
                           currency=economics.currency, treatment=treatment, last_settlement=last,
                           market_price=market, market_source=source, variation_exchanged=exchanged,
                           unsettled_move=move, amount_at_stake=stake, discount_to=discount_to,
                           diagnostics=tuple(notes))
