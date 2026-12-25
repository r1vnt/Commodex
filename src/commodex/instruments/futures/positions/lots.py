"""Lot matching, for reporting only.

Lots say which opening trades a closing trade is reported against, so that
realised and unrealised profit can be split for accounting. They never change
what is owed: variation depends only on the position and settlement prices
(see :mod:`.holding` and the shared variation engine), and total profit since
entry is the same under every method. Only the split moves.

Methods: FIFO, LIFO, AVERAGE (one pooled lot per side) and SPECIFIED (the
caller names the opening events each closing event matches).

Every lot carries its exact money cost. When part of an average lot closes,
the cost released is rounded to ``allocation_quantum`` (one cent by default)
and the remainder stays with the open lot, so realised plus unrealised always
equals profit since entry to the last cent of money, with nothing lost to an
average price that has no finite decimal form.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from fractions import Fraction
from typing import ClassVar

from ..base import FuturesInstrument
from ..enums import LotMethod, PositionEventKind, TradeSide
from ..exceptions import FuturesHoldingError, FuturesValidationError
from ..types import exact_decimal
from .ledger import PositionLedger

__all__ = [
    "Lot",
    "LotMatch",
    "LotReport",
    "match_lots",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class Lot:
    """Open contracts from one opening event (or the pooled average lot).

    ``cost`` is authoritative: the money paid (long) or received (short) for
    these contracts. ``price`` is ``cost`` per unit of quoted price, for display.
    """

    open_event_id: str
    side: TradeSide  # BUY: long lot, SELL: short lot
    contracts: int
    cost: Decimal
    price: Decimal
    opened_at: datetime


@dataclass(frozen=True, slots=True, kw_only=True)
class LotMatch:
    """``contracts`` from an opening lot closed by a closing event."""

    open_event_id: str
    close_event_id: str
    side: TradeSide
    contracts: int
    cost_released: Decimal  # money cost of the closed contracts
    proceeds: Decimal  # money value of the closing price (or the offsetting lot's cost)
    realised: Decimal


@dataclass(frozen=True, slots=True, kw_only=True)
class LotReport:
    """Open lots and matches for one account and contract under one method."""

    affects_variation: ClassVar[bool] = False

    method: LotMethod
    instrument: FuturesInstrument
    open_lots: tuple[Lot, ...]
    matches: tuple[LotMatch, ...]

    @property
    def realised(self) -> Decimal:
        return sum((m.realised for m in self.matches), Decimal(0))

    def unrealised(self, mark_price) -> Decimal:
        """Profit on the open lots at ``mark_price``."""
        mark = exact_decimal(mark_price, "mark_price")
        economics = self.instrument.economics
        return sum((lot.side.sign * (economics.notional(mark, lot.contracts) - lot.cost) for lot in self.open_lots),
                   Decimal(0))


def _share(cost: Decimal, part: int, whole: int, quantum: Decimal) -> Decimal:
    """``cost * part / whole``: exact when it has a finite decimal form, else rounded to ``quantum``."""
    if part == whole:
        return cost
    exact = Fraction(cost) * part / whole
    denominator = exact.denominator
    for factor in (2, 5):
        while denominator % factor == 0:
            denominator //= factor
    with localcontext() as ctx:
        ctx.prec = 100
        share = Decimal(exact.numerator) / Decimal(exact.denominator)
    return share if denominator == 1 else share.quantize(quantum, rounding=ROUND_HALF_EVEN)


class _Pool:
    def __init__(self, side: TradeSide, method: LotMethod, quantum: Decimal):
        self.side, self.method, self.quantum = side, method, quantum
        self.lots: list[list] = []  # [event_id, contracts, cost, opened_at]

    def open(self, event_id, contracts, cost, at):
        if self.method is LotMethod.AVERAGE and self.lots:
            self.lots[0][1] += contracts
            self.lots[0][2] += cost
        else:
            self.lots.append(["average" if self.method is LotMethod.AVERAGE else event_id, contracts, cost, at])

    def _release(self, lot, size):
        cost = _share(lot[2], size, lot[1], self.quantum)
        lot[1] -= size
        lot[2] -= cost
        return lot[0], size, cost

    def take(self, contracts, close_event_id, specified):
        """Remove ``contracts``, returning (open_event_id, contracts, cost released) pieces."""
        pieces = []
        if self.method is LotMethod.SPECIFIED:
            wanted = (specified or {}).get(close_event_id)
            if wanted is None:
                raise FuturesHoldingError(f"Specified matching needs an instruction for closing event {close_event_id}")
            if sum(wanted.values()) != contracts:
                raise FuturesHoldingError(
                    f"Event {close_event_id} closes {contracts} {self.side.value} contracts; the instruction "
                    f"names {sum(wanted.values())}")
            for open_id, size in wanted.items():
                lot = next((lot for lot in self.lots if lot[0] == open_id), None)
                if lot is None or lot[1] < size:
                    raise FuturesHoldingError(f"Open lot {open_id} cannot supply {size} contracts to {close_event_id}")
                pieces.append(self._release(lot, size))
        else:
            remaining = contracts
            while remaining:
                lot = self.lots[-1] if self.method is LotMethod.LIFO else self.lots[0]
                piece = self._release(lot, min(remaining, lot[1]))
                pieces.append(piece)
                remaining -= piece[1]
                self.lots = [lot for lot in self.lots if lot[1]]
        self.lots = [lot for lot in self.lots if lot[1]]
        return pieces


def match_lots(ledger: PositionLedger, account_id, instrument: FuturesInstrument, as_of: datetime, *,
               method: LotMethod | str = LotMethod.FIFO, specified: Mapping[str, Mapping[str, int]] | None = None,
               known_at: datetime | None = None, allocation_quantum: Decimal = Decimal("0.01")) -> LotReport:
    """Match closing events to opening lots for reporting.

    ``specified`` maps each closing event id to ``{opening event id: contracts}``
    and is required for every closing event under ``SPECIFIED``; for an offset
    in a gross account the short side is keyed ``"<offset id>:short"``.
    """
    method = LotMethod(method)
    quantum = exact_decimal(allocation_quantum, "allocation_quantum")
    if quantum <= 0:
        raise FuturesValidationError("allocation_quantum is positive")
    economics = instrument.economics
    pools = {side: _Pool(side, method, quantum) for side in (TradeSide.BUY, TradeSide.SELL)}
    matches = []

    def realised(side, cost, proceeds):
        return proceeds - cost if side is TradeSide.BUY else cost - proceeds

    for step in ledger.replay(account_id, instrument.instrument_id, as_of=as_of, known_at=known_at):
        event = step.event
        if event.kind is PositionEventKind.OFFSET:
            size = event.offset_contracts
            longs = pools[TradeSide.BUY].take(size, event.event_id, specified)
            shorts = pools[TradeSide.SELL].take(
                size, f"{event.event_id}:short" if method is LotMethod.SPECIFIED else event.event_id, specified)
            # Pair long and short pieces contract by contract: no money moves, the profit is short cost - long cost.
            short_pieces = [[oid, n, cost] for oid, n, cost in shorts]
            for long_id, long_size, long_cost in longs:
                left, left_cost = long_size, long_cost
                while left:
                    short = short_pieces[0]
                    take = min(left, short[1])
                    l_cost = _share(left_cost, take, left, quantum)
                    s_cost = _share(short[2], take, short[1], quantum)
                    matches.append(LotMatch(open_event_id=long_id, close_event_id=event.event_id, side=TradeSide.BUY,
                                            contracts=take, cost_released=l_cost, proceeds=s_cost,
                                            realised=s_cost - l_cost))
                    matches.append(LotMatch(open_event_id=short[0], close_event_id=event.event_id,
                                            side=TradeSide.SELL, contracts=take, cost_released=s_cost,
                                            proceeds=s_cost, realised=Decimal(0)))
                    left, left_cost = left - take, left_cost - l_cost
                    short[1], short[2] = short[1] - take, short[2] - s_cost
                    if not short[1]:
                        short_pieces.pop(0)
            continue
        for side, change in ((TradeSide.BUY, step.long_change), (TradeSide.SELL, step.short_change)):
            if change > 0:
                pools[side].open(event.event_id, change, economics.notional(event.price, change), event.occurred_at)
            elif change < 0:
                for open_id, size, cost in pools[side].take(-change, event.event_id, specified):
                    proceeds = economics.notional(event.price, size)
                    matches.append(LotMatch(open_event_id=open_id, close_event_id=event.event_id, side=side,
                                            contracts=size, cost_released=cost, proceeds=proceeds,
                                            realised=realised(side, cost, proceeds)))

    def display_price(cost, contracts):
        with localcontext() as ctx:
            ctx.prec = 34
            return cost / (economics.multiplier * contracts)

    open_lots = tuple(Lot(open_event_id=oid, side=side, contracts=n, cost=cost, price=display_price(cost, n),
                          opened_at=at)
                      for side, pool in pools.items() for oid, n, cost, at in pool.lots)
    return LotReport(method=method, instrument=instrument, open_lots=open_lots, matches=tuple(matches))
