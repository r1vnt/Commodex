"""The cost of a roll, reported as three separate figures.

* **Spread paid**: the calendar spread actually transacted, from the
  executed prices. For a long roll (sell the old contract, buy the new one)
  it is new minus old; for a short roll, old minus new. It is the price of
  carrying exposure forward, not a trading loss.
* **Slippage**: executed prices against reference prices you supply (for
  example the settlement or mid prices at the decision time). Paying more
  on a buy, or receiving less on a sell, is a positive cost.
* **Fees**: exchange, clearing and brokerage charges, as supplied per trade.

The three are never added into a price or into one another. Positive
figures are costs, negative figures are gains. All money is in the
contracts' settlement currency.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal

from ..base import FuturesTrade
from ..exceptions import FuturesValidationError
from ..types import exact_decimal
from .executions import RollExecution

__all__ = ["LegSlippage", "RollCosts", "RollFee", "roll_costs"]


@dataclass(frozen=True, slots=True, kw_only=True)
class RollFee:
    trade_id: str
    amount: Decimal  # positive: a charge
    currency: str
    kind: str  # "exchange", "clearing", "brokerage", ...
    source: str

    def __post_init__(self):
        object.__setattr__(self, "amount", exact_decimal(self.amount, "amount"))
        if not self.kind.strip() or not self.source.strip():
            raise FuturesValidationError("A fee states its kind and source")


@dataclass(frozen=True, slots=True, kw_only=True)
class LegSlippage:
    trade_id: str
    instrument_id: str
    executed: Decimal
    reference: Decimal
    cost: Decimal  # money, positive: worse than the reference


@dataclass(frozen=True, slots=True, kw_only=True)
class RollCosts:
    roll_id: str
    currency: str
    contracts_closed: int
    contracts_opened: int
    spread_paid_quoted: Decimal | None  # per unit, quoted price units; None if not comparable
    spread_paid: Decimal | None  # money on the opened quantity
    slippage: Decimal | None  # None while a reference price is missing
    slippage_by_leg: tuple[LegSlippage, ...]
    missing_references: tuple[str, ...]
    fees: Decimal
    fees_by_kind: tuple[tuple[str, Decimal], ...]
    notes: tuple[str, ...] = ()

    @property
    def execution_cost(self) -> Decimal | None:
        """Slippage plus fees: the cost of executing the roll, excluding the spread itself."""
        return None if self.slippage is None else self.slippage + self.fees


def _vwap(trades: tuple[FuturesTrade, ...]) -> Decimal | None:
    contracts = sum(t.contracts for t in trades)
    if not contracts:
        return None
    return sum((t.price * t.contracts for t in trades), Decimal(0)) / contracts


def roll_costs(execution: RollExecution, *, reference_prices: Mapping[str, object] | None = None,
               fees: Iterable[RollFee] = ()) -> RollCosts:
    """Spread paid, slippage and fees of ``execution``, kept apart."""
    ins = execution.instruction
    src, tgt = ins.from_instrument.economics, ins.to_instrument.economics
    if src.currency != tgt.currency:
        raise FuturesValidationError("Roll costs need both contracts in one settlement currency")
    currency = tgt.currency
    notes = []
    sign = Decimal(1) if ins.holding_side == "long" else Decimal(-1)

    spread_quoted = spread_money = None
    close_px, open_px = _vwap(execution.closing), _vwap(execution.opening)
    if close_px is not None and open_px is not None:
        if src.quotation_unit != tgt.quotation_unit or src.price_scale != tgt.price_scale:
            notes.append("spread not computed: the contracts are quoted differently")
        else:
            spread_quoted = sign * (open_px - close_px)
            spread_money = tgt.settlement_price(spread_quoted) * tgt.quantity(execution.opened)
    elif execution.closing or execution.opening:
        notes.append("spread not computed: only one leg has filled")

    legs, missing = [], []
    for trade in (*execution.closing, *execution.opening):
        iid = str(trade.instrument.instrument_id)
        if reference_prices is None or iid not in reference_prices:
            if iid not in missing:
                missing.append(iid)
            continue
        reference = exact_decimal(reference_prices[iid], "reference price")
        direction = Decimal(1) if trade.side.value == "buy" else Decimal(-1)
        economics = trade.instrument.economics
        cost = economics.settlement_price(direction * (trade.price - reference)) * economics.quantity(trade.contracts)
        legs.append(LegSlippage(trade_id=str(trade.trade_id), instrument_id=iid, executed=trade.price,
                                reference=reference, cost=cost))
    slippage = None if missing else sum((leg.cost for leg in legs), Decimal(0))

    trade_ids = {str(t.trade_id) for t in (*execution.closing, *execution.opening)}
    total, by_kind = Decimal(0), {}
    for fee in fees:
        if fee.trade_id not in trade_ids:
            raise FuturesValidationError(f"Fee for trade {fee.trade_id}, which is not part of roll {ins.roll_id}")
        if fee.currency != currency:
            raise FuturesValidationError(f"Fee in {fee.currency}; convert it to {currency} before costing the roll")
        total += fee.amount
        by_kind[fee.kind] = by_kind.get(fee.kind, Decimal(0)) + fee.amount
    return RollCosts(roll_id=ins.roll_id, currency=currency, contracts_closed=execution.closed,
                     contracts_opened=execution.opened, spread_paid_quoted=spread_quoted, spread_paid=spread_money,
                     slippage=slippage, slippage_by_leg=tuple(legs), missing_references=tuple(missing), fees=total,
                     fees_by_kind=tuple(sorted(by_kind.items())), notes=tuple(notes))
