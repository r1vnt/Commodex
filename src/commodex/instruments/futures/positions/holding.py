"""Holdings recalculated from the ledger, and what they report.

Two numbers are kept apart on purpose:

* **settled variation**: the variation payments that have actually been
  made. They come from the shared engine
  (``cashflows.margin.variation_margin``), the only producer of variation
  payments; this module adds up what it is given and never creates one.
* **profit since entry**: the change in value from each trade price to the
  mark price. It is the same under every lot method.

They differ whenever a trade price is not the last settlement price, or the
mark is not yet settled; the difference is reported, never paid.

:func:`variation_inputs` turns ledger events into the opening position and
fills the engine expects, converted to major currency per physical unit as
:meth:`ContractEconomics.engine_inputs` requires.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from ...cashflows.margin.variation_margin import TradeFill, VariationMarginResult
from ..base import FuturesHolding, FuturesInstrument
from ..enums import LotMethod
from ..exceptions import FuturesValidationError
from ..types import exact_decimal
from .ledger import PositionLedger
from .lots import LotReport, match_lots

__all__ = [
    "HoldingSummary",
    "VariationInputs",
    "holdings_for",
    "summarise_holding",
    "variation_inputs",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class HoldingSummary:
    """A holding with its settled variation and its profit since entry, reported separately."""

    holding: FuturesHolding
    currency: str
    mark_price: Decimal
    settled_variation: Decimal  # sum of supplied engine payments; positive = received
    profit_since_entry: Decimal  # from trade prices to the mark; method-independent
    lots: LotReport

    @property
    def realised_profit(self) -> Decimal:
        return self.lots.realised

    @property
    def unrealised_profit(self) -> Decimal:
        return self.lots.unrealised(self.mark_price)

    @property
    def unsettled_difference(self) -> Decimal:
        """Profit since entry not yet reflected in settled variation. A reporting figure, not a payment."""
        return self.profit_since_entry - self.settled_variation


def holdings_for(ledger: PositionLedger, instrument: FuturesInstrument, as_of: datetime, *,
                 known_at: datetime | None = None) -> tuple[FuturesHolding, ...]:
    """Every account's holding in ``instrument`` at ``as_of``, flat ones included."""
    return tuple(ledger.holding(account, instrument, as_of, known_at=known_at)
                 for account in ledger.accounts_in(instrument.instrument_id))


def _variation_amount(item, instrument) -> Decimal:
    if isinstance(item, VariationMarginResult):
        if str(item.cashflow.instrument_id) != str(instrument.instrument_id):
            raise FuturesValidationError(f"Variation result {item.cashflow.cashflow_id} is for another contract")
        if str(item.cashflow.currency) != str(instrument.economics.currency):
            raise FuturesValidationError("Variation is in a different currency from the contract")
        return item.total_signed_variation
    return exact_decimal(item, "variation")


def summarise_holding(ledger: PositionLedger, account_id, instrument: FuturesInstrument, as_of: datetime, *,
                      mark_price, variation: Iterable[VariationMarginResult | Decimal] = (),
                      lot_method: LotMethod | str = LotMethod.FIFO, specified=None,
                      known_at: datetime | None = None, allocation_quantum: Decimal = Decimal("0.01")
                      ) -> HoldingSummary:
    """The holding at ``as_of`` with settled variation and profit since entry kept apart.

    ``variation`` is what the engine has paid this account in this contract
    (its results, or their signed amounts). ``mark_price`` is in quoted
    units.
    """
    mark = exact_decimal(mark_price, "mark_price")
    economics = instrument.economics
    steps = ledger.replay(account_id, instrument.instrument_id, as_of=as_of, known_at=known_at)
    net = steps[-1].net_after if steps else 0
    # Cash method: every priced change is bought or sold at its price; the remainder is marked.
    profit = economics.value_of_move(mark, net) - sum(
        (economics.value_of_move(s.event.price, s.long_change - s.short_change)
         for s in steps if s.event.price is not None), Decimal(0))
    lots = match_lots(ledger, account_id, instrument, as_of, method=lot_method, specified=specified,
                      known_at=known_at, allocation_quantum=allocation_quantum)
    if lots.realised + lots.unrealised(mark) != profit:
        raise FuturesValidationError("Lot split does not reconcile to profit since entry")
    return HoldingSummary(
        holding=ledger.holding(account_id, instrument, as_of, known_at=known_at),
        currency=str(economics.currency), mark_price=mark,
        settled_variation=sum((_variation_amount(v, instrument) for v in variation), Decimal(0)),
        profit_since_entry=profit, lots=lots)


@dataclass(frozen=True, slots=True, kw_only=True)
class VariationInputs:
    """Opening position and fills for one settlement period, ready for the shared engine.

    ``multiplier`` is the physical contract size; prices are in major
    currency per physical unit, so convert settlement prices with
    ``instrument.economics.settlement_price`` before calling the engine.
    """

    opening_position: Decimal
    closing_position: Decimal
    trades: tuple[TradeFill, ...]
    multiplier: Decimal


def variation_inputs(ledger: PositionLedger, account_id, instrument: FuturesInstrument, *,
                     period_start: datetime, period_end: datetime,
                     known_at: datetime | None = None) -> VariationInputs:
    """The engine inputs for changes after ``period_start`` up to ``period_end``."""
    if period_end <= period_start:
        raise FuturesValidationError("A settlement period ends after it starts")
    known_at = known_at or period_end
    economics = instrument.economics
    steps = ledger.replay(account_id, instrument.instrument_id, as_of=period_end, known_at=known_at)
    opening = 0
    fills = []
    for step in steps:
        change = step.long_change - step.short_change
        if step.event.occurred_at <= period_start:
            opening = step.net_after
        elif change:
            fills.append(TradeFill(trade_id=step.event.event_id, quantity_delta=Decimal(change),
                                   trade_price=economics.settlement_price(step.event.price),
                                   executed_at=step.event.occurred_at))
    closing = steps[-1].net_after if steps else 0
    return VariationInputs(opening_position=Decimal(opening), closing_position=Decimal(closing),
                           trades=tuple(fills), multiplier=economics.contract_size)
