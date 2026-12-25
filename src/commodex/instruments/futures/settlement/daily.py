"""Daily variation for one clearing period.

    VM_t = Q_c [ N_{t-1} (F_t - F_{t-1}) + sum_i n_i (F_t - p_i) ]

``N_{t-1}`` is the signed holding at the previous close and each ``n_i`` a
signed trade during the day at price ``p_i``. :func:`variation_amount` is the
formula in contract terms, used for checks and explanations; every payment is
struck by :func:`strike_variation`, which calls the shared engine
(``cashflows.margin.variation_margin``), the only producer of variation
payments, after converting quoted prices to major currency per physical unit.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from ...cashflows.margin.classification import MarginSettlementModel
from ...cashflows.margin.variation_margin import (
    TradeFill,
    VariationMarginResult,
    calculate_variation_margin,
)
from ...cashflows.metadata import CashFlowMetadata
from ...cashflows.references import PartyReference
from ..base import FuturesInstrument
from ..enums import VariationTreatment
from ..exceptions import FuturesValidationError, InvalidFuturesQuantityError
from ..types import exact_decimal

__all__ = [
    "PeriodFill",
    "settlement_model_for",
    "strike_variation",
    "variation_amount",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class PeriodFill:
    """A signed change in contracts during a period, at a quoted price."""

    fill_id: str
    contracts: int
    price: Decimal
    at: datetime | None = None

    def __post_init__(self):
        if type(self.contracts) is not int or not self.contracts:
            raise InvalidFuturesQuantityError("A fill changes a non-zero whole number of contracts")
        object.__setattr__(self, "price", exact_decimal(self.price, "price"))


def variation_amount(instrument: FuturesInstrument, *, opening: int, prior_price, settlement_price,
                     fills: Iterable[PeriodFill] = ()) -> Decimal:
    """The period's variation in the contract currency, from quoted prices (positive: received by the holder)."""
    economics = instrument.economics
    settle = exact_decimal(settlement_price, "settlement_price")
    total = Decimal(0)
    if opening:
        if prior_price is None:
            raise FuturesValidationError("A prior settlement price is needed for an open holding")
        total += economics.value_of_move(settle - exact_decimal(prior_price, "prior_price"), opening)
    for fill in fills:
        total += economics.value_of_move(settle - fill.price, fill.contracts)
    return total


def settlement_model_for(instrument: FuturesInstrument) -> MarginSettlementModel:
    if instrument.settlement_terms.variation is VariationTreatment.COLLATERALISED_TO_MARKET:
        return MarginSettlementModel.COLLATERALISED_TO_MARKET
    return MarginSettlementModel.SETTLED_TO_MARKET


def strike_variation(*, cashflow_id: str, instrument: FuturesInstrument, holder: PartyReference,
                     clearing_house: PartyReference, session: date, payment_date: date | None, opening: int,
                     prior_price, settlement_price, fills: Iterable[PeriodFill] = (),
                     attributes: dict | None = None) -> VariationMarginResult:
    """The period's variation payment, struck by the shared engine.

    The result is checked against :func:`variation_amount`, so conversion
    and formula can never drift apart.
    """
    economics = instrument.economics
    fills = tuple(fills)
    result = calculate_variation_margin(
        cashflow_id=cashflow_id, instrument_id=instrument.instrument_id, currency=economics.currency,
        holder=holder, counterparty_or_clearing_house=clearing_house, settlement_date=session,
        payment_date=payment_date, opening_position=Decimal(opening),
        previous_settlement_price=economics.settlement_price(prior_price) if prior_price is not None else None,
        current_settlement_price=economics.settlement_price(settlement_price),
        contract_multiplier=economics.contract_size,
        trades=tuple(TradeFill(trade_id=f.fill_id, quantity_delta=Decimal(f.contracts),
                               trade_price=economics.settlement_price(f.price), executed_at=f.at) for f in fills),
        settlement_model=settlement_model_for(instrument), perspective_party=holder,
        metadata=CashFlowMetadata(attributes=dict(attributes or {})))
    expected = variation_amount(instrument, opening=opening, prior_price=prior_price,
                                settlement_price=settlement_price, fills=fills)
    if result.total_signed_variation != expected:
        raise FuturesValidationError(
            f"Engine variation {result.total_signed_variation} differs from the contract formula {expected}")
    return result
