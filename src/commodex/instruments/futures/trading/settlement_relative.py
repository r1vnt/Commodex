"""Settlement-relative trades: TAS and TAM, priced as a differential to a later price.

A trade at settlement (TAS) agrees a differential now (for example −2 ticks)
and takes its price from that session's settlement price when it is
published. A trade at marker (TAM) does the same against a marker price
fixed at a stated time. Until the reference is published the trade is open
and unpriced: no last trade or earlier settlement price is ever substituted.
Only a published reference for the trade's own contract, session and kind can
price it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from ..base import FuturesInstrument, FuturesTrade
from ..enums import TradeSide
from ..exceptions import (
    FuturesValidationError,
    InvalidFuturesPriceError,
    InvalidFuturesQuantityError,
)
from ..identifiers import AccountId, InstrumentId, TradeId
from ..types import exact_decimal

__all__ = ["PublishedReference", "ReferenceKind", "SettlementRelativeTrade", "TradeAtStatus"]


class ReferenceKind(StrEnum):
    SETTLEMENT = "settlement"  # TAS: the session's settlement price
    MARKER = "marker"  # TAM: a marker price fixed at a stated time


class TradeAtStatus(StrEnum):
    UNPRICED = "unpriced"
    PRICED = "priced"


@dataclass(frozen=True, slots=True, kw_only=True)
class PublishedReference:
    """A published settlement or marker price for one contract and session."""

    instrument_id: InstrumentId
    session_date: date
    kind: ReferenceKind
    price: Decimal
    published_at: datetime
    marker_id: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "kind", ReferenceKind(self.kind))
        object.__setattr__(self, "price", exact_decimal(self.price, "price"))
        if type(self.session_date) is not date:
            raise FuturesValidationError("session_date is a date")
        if not isinstance(self.published_at, datetime) or self.published_at.utcoffset() is None:
            raise FuturesValidationError("published_at is a timezone-aware datetime")
        if (self.kind is ReferenceKind.MARKER) != (self.marker_id is not None):
            raise FuturesValidationError("A marker price names its marker, and only a marker does")


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementRelativeTrade:
    """A TAS or TAM trade: a known differential and an unknown price.

    ``differential`` is in quoted units and must be on the tick grid and,
    when ``max_ticks`` is given, within that many ticks of the reference.
    ``session_date`` is the session whose reference prices the trade
    (normally the trade date). ``marker_id`` names the marker of a TAM trade.
    """

    trade_id: TradeId
    instrument: FuturesInstrument
    account_id: AccountId
    side: TradeSide
    contracts: int
    kind: ReferenceKind
    differential: Decimal
    executed_at: datetime
    session_date: date
    marker_id: str | None = None
    max_ticks: int | None = None

    def __post_init__(self):
        object.__setattr__(self, "trade_id", TradeId(self.trade_id))
        object.__setattr__(self, "account_id", AccountId(self.account_id))
        object.__setattr__(self, "side", TradeSide(self.side))
        object.__setattr__(self, "kind", ReferenceKind(self.kind))
        if not isinstance(self.instrument, FuturesInstrument):
            raise FuturesValidationError("A settlement-relative trade is in a listed FuturesInstrument")
        if type(self.contracts) is not int or self.contracts <= 0:
            raise InvalidFuturesQuantityError("A trade is for a positive whole number of contracts")
        differential = self.instrument.economics.check_on_tick(self.differential)
        object.__setattr__(self, "differential", differential)
        if self.max_ticks is not None:
            if type(self.max_ticks) is not int or self.max_ticks < 0:
                raise FuturesValidationError("max_ticks is a non-negative whole number")
            if abs(differential) > self.max_ticks * self.instrument.economics.tick_size:
                raise InvalidFuturesPriceError(
                    f"A differential of {differential} exceeds {self.max_ticks} ticks")
        if not isinstance(self.executed_at, datetime) or self.executed_at.utcoffset() is None:
            raise FuturesValidationError("executed_at is a timezone-aware datetime")
        if type(self.session_date) is not date:
            raise FuturesValidationError("session_date is a date")
        if (self.kind is ReferenceKind.MARKER) != (self.marker_id is not None):
            raise FuturesValidationError("A TAM trade names its marker, and a TAS trade does not")

    def status(self, reference: PublishedReference | None = None, *, as_of: datetime | None = None) -> TradeAtStatus:
        return TradeAtStatus.PRICED if self._usable(reference, as_of) else TradeAtStatus.UNPRICED

    def _usable(self, reference: PublishedReference | None, as_of: datetime | None) -> bool:
        if reference is None:
            return False
        if not isinstance(reference, PublishedReference):
            raise FuturesValidationError("Price a TAS or TAM trade from a PublishedReference")
        if reference.instrument_id != self.instrument.instrument_id or reference.session_date != self.session_date \
                or reference.kind is not self.kind or reference.marker_id != self.marker_id:
            raise InvalidFuturesPriceError(
                f"{self.trade_id} prices from the {self.kind.value} of {self.instrument.instrument_id} on "
                f"{self.session_date}, not {reference.kind.value} of {reference.instrument_id} on "
                f"{reference.session_date}")
        return as_of is None or reference.published_at <= as_of

    def price(self, reference: PublishedReference | None = None, *, as_of: datetime | None = None) -> Decimal | None:
        """The trade price, or None while the reference is unpublished (at ``as_of``)."""
        if not self._usable(reference, as_of):
            return None
        return reference.price + self.differential

    def priced_trade(self, reference: PublishedReference | None = None, *,
                     as_of: datetime | None = None) -> FuturesTrade | None:
        """The trade with its price once the reference is published; None (still open) before that.

        The reference may be finer than the tick grid, so the priced trade is
        marked off-tick where it needs to be.
        """
        price = self.price(reference, as_of=as_of)
        if price is None:
            return None
        return FuturesTrade(trade_id=self.trade_id, instrument=self.instrument, account_id=self.account_id,
                            side=self.side, contracts=self.contracts, price=price, executed_at=self.executed_at,
                            trade_date=self.session_date, off_tick=not self.instrument.economics.is_on_tick(price))
