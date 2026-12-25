"""Executions: fills, partial fills, corrections and busts, with trade and clearing dates.

An order fills in one or more fills. A fill may later be corrected (its price
or size changed by the venue) or busted (cancelled). Nothing is overwritten:
:class:`ExecutionRecord` keeps every fill, correction and bust with the time it
was recorded, and :meth:`ExecutionRecord.trades` gives the trades in force as
known at a cutoff. A correction recorded after the cutoff is invisible to it.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from ..base import FuturesInstrument, FuturesTrade
from ..enums import TradeSide
from ..exceptions import FuturesValidationError, InvalidFuturesQuantityError
from ..identifiers import AccountId
from ..references import PartyReference
from ..types import exact_decimal

__all__ = ["ExecutionRecord", "ExecutionStatus", "Fill", "FillBust", "FillCorrection", "FillVersion"]


class ExecutionStatus(StrEnum):
    UNFILLED = "unfilled"
    PARTIALLY_FILLED = "partially_filled"
    FILLED = "filled"
    BUSTED = "busted"  # every fill was busted


def _aware(value, name) -> datetime:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise FuturesValidationError(f"{name} is a timezone-aware datetime")
    return value


@dataclass(frozen=True, slots=True, kw_only=True)
class Fill:
    """One fill: part (or all) of an order, at one price.

    ``trade_date`` defaults from the contract's trading-day convention;
    ``clearing_date`` (when the clearing house registers the fill) defaults
    to the trade date. ``recorded_at`` is when the fill became known.
    """

    fill_id: str
    instrument: FuturesInstrument
    side: TradeSide
    contracts: int
    price: Decimal
    executed_at: datetime
    recorded_at: datetime | None = None
    trade_date: date | None = None
    clearing_date: date | None = None
    venue_execution_id: str | None = None

    def __post_init__(self):
        if not isinstance(self.fill_id, str) or not self.fill_id.strip():
            raise FuturesValidationError("A fill has an id")
        if not isinstance(self.instrument, FuturesInstrument):
            raise FuturesValidationError("A fill is in a listed FuturesInstrument")
        object.__setattr__(self, "side", TradeSide(self.side))
        if type(self.contracts) is not int or self.contracts <= 0:
            raise InvalidFuturesQuantityError("A fill is for a positive whole number of contracts")
        object.__setattr__(self, "price", exact_decimal(self.price, "price"))
        _aware(self.executed_at, "executed_at")
        object.__setattr__(self, "recorded_at", _aware(self.recorded_at or self.executed_at, "recorded_at"))
        if self.recorded_at < self.executed_at:
            raise FuturesValidationError("A fill cannot be recorded before it was executed")


@dataclass(frozen=True, slots=True, kw_only=True)
class FillCorrection:
    """A venue correction to a fill's price and/or size, recorded at ``recorded_at``."""

    correction_id: str
    fill_id: str
    recorded_at: datetime
    price: Decimal | None = None
    contracts: int | None = None
    reason: str = ""

    def __post_init__(self):
        _aware(self.recorded_at, "recorded_at")
        if self.price is None and self.contracts is None:
            raise FuturesValidationError("A correction changes the price, the size or both")
        if self.price is not None:
            object.__setattr__(self, "price", exact_decimal(self.price, "price"))
        if self.contracts is not None and (type(self.contracts) is not int or self.contracts <= 0):
            raise InvalidFuturesQuantityError("A corrected size is a positive whole number of contracts")


@dataclass(frozen=True, slots=True, kw_only=True)
class FillBust:
    """A venue cancellation of a fill, recorded at ``recorded_at``."""

    bust_id: str
    fill_id: str
    recorded_at: datetime
    reason: str = ""

    def __post_init__(self):
        _aware(self.recorded_at, "recorded_at")


@dataclass(frozen=True, slots=True, kw_only=True)
class FillVersion:
    """One state of a fill: as filled, or after a correction (``busted`` once cancelled)."""

    fill_id: str
    version: int
    price: Decimal
    contracts: int
    recorded_at: datetime
    busted: bool = False
    source_id: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ExecutionRecord:
    """Every fill of one order, with corrections and busts, for one account.

    ``ordered_contracts`` is the order size, so partial fills are visible.
    """

    order_id: str
    account_id: AccountId
    ordered_contracts: int
    fills: tuple[Fill, ...] = ()
    corrections: tuple[FillCorrection, ...] = ()
    busts: tuple[FillBust, ...] = ()
    cleared_with: PartyReference | None = None

    def __post_init__(self):
        object.__setattr__(self, "account_id", AccountId(self.account_id))
        if type(self.ordered_contracts) is not int or self.ordered_contracts <= 0:
            raise InvalidFuturesQuantityError("An order is for a positive whole number of contracts")
        fills = tuple(self.fills)
        ids = [f.fill_id for f in fills]
        if len(set(ids)) != len(ids):
            raise FuturesValidationError("Each fill id appears once")
        if len({(f.instrument.instrument_id, f.side) for f in fills}) > 1:
            raise FuturesValidationError("An order fills in one contract on one side")
        object.__setattr__(self, "fills", fills)
        object.__setattr__(self, "corrections", tuple(sorted(self.corrections, key=lambda c: c.recorded_at)))
        object.__setattr__(self, "busts", tuple(self.busts))
        for item in (*self.corrections, *self.busts):
            if item.fill_id not in ids:
                raise FuturesValidationError(f"No fill {item.fill_id} to amend")
        if len({b.fill_id for b in self.busts}) != len(self.busts):
            raise FuturesValidationError("A fill is busted once")
        if self.filled_contracts() > self.ordered_contracts:  # live fills at their corrected sizes
            raise InvalidFuturesQuantityError("Fills exceed the order size")

    def with_fill(self, fill: Fill) -> ExecutionRecord:
        return replace(self, fills=(*self.fills, fill))

    def with_correction(self, correction: FillCorrection) -> ExecutionRecord:
        return replace(self, corrections=(*self.corrections, correction))

    def with_bust(self, bust: FillBust) -> ExecutionRecord:
        return replace(self, busts=(*self.busts, bust))

    def history(self, fill_id: str, *, as_of: datetime | None = None) -> tuple[FillVersion, ...]:
        """Every version of one fill known at ``as_of``, oldest first."""
        fill = next((f for f in self.fills if f.fill_id == fill_id), None)
        if fill is None:
            raise FuturesValidationError(f"No fill {fill_id}")
        if as_of is not None and fill.recorded_at > as_of:
            return ()
        versions = [FillVersion(fill_id=fill_id, version=1, price=fill.price, contracts=fill.contracts,
                                recorded_at=fill.recorded_at, source_id=fill.venue_execution_id)]
        for c in self.corrections:
            if c.fill_id == fill_id and (as_of is None or c.recorded_at <= as_of):
                last = versions[-1]
                versions.append(FillVersion(fill_id=fill_id, version=last.version + 1,
                                            price=c.price if c.price is not None else last.price,
                                            contracts=c.contracts if c.contracts is not None else last.contracts,
                                            recorded_at=c.recorded_at, source_id=c.correction_id))
        bust = next((b for b in self.busts if b.fill_id == fill_id and (as_of is None or b.recorded_at <= as_of)),
                    None)
        if bust is not None:
            last = versions[-1]
            versions.append(replace(last, version=last.version + 1, recorded_at=bust.recorded_at, busted=True,
                                    source_id=bust.bust_id))
        return tuple(versions)

    def current(self, *, as_of: datetime | None = None) -> tuple[tuple[Fill, FillVersion], ...]:
        """Each live fill with its latest version known at ``as_of``."""
        out = []
        for fill in self.fills:
            versions = self.history(fill.fill_id, as_of=as_of)
            if versions and not versions[-1].busted:
                out.append((fill, versions[-1]))
        return tuple(out)

    def filled_contracts(self, *, as_of: datetime | None = None) -> int:
        return sum(v.contracts for _, v in self.current(as_of=as_of))

    def status(self, *, as_of: datetime | None = None) -> ExecutionStatus:
        known = [f for f in self.fills if as_of is None or f.recorded_at <= as_of]
        filled = self.filled_contracts(as_of=as_of)
        if not known:
            return ExecutionStatus.UNFILLED
        if filled == 0:
            return ExecutionStatus.BUSTED
        return ExecutionStatus.FILLED if filled >= self.ordered_contracts else ExecutionStatus.PARTIALLY_FILLED

    def average_price(self, *, as_of: datetime | None = None) -> Decimal | None:
        """Contract-weighted average price of the live fills (exact)."""
        live = self.current(as_of=as_of)
        total = sum(v.contracts for _, v in live)
        if not total:
            return None
        return sum((v.price * v.contracts for _, v in live), Decimal(0)) / total

    def trades(self, *, as_of: datetime | None = None) -> tuple[FuturesTrade, ...]:
        """One trade per live fill, at its latest known price and size."""
        return tuple(FuturesTrade(
            trade_id=fill.fill_id, instrument=fill.instrument, account_id=self.account_id, side=fill.side,
            contracts=version.contracts, price=version.price, executed_at=fill.executed_at,
            trade_date=fill.trade_date, clearing_date=fill.clearing_date, cleared_with=self.cleared_with)
            for fill, version in self.current(as_of=as_of))
