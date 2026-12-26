"""Append-only position ledger for futures accounts.

Every change to a position is an event; nothing is edited or removed. A
holding is always recalculated by replaying the effective events: those not
undone by a later ``REVERSAL``. A bust is a reversal on its own; a correction
is a reversal plus a replacement event, so the original stays readable.

Each event carries its signed net change in contracts. Gross accounts, which
hold long and short contracts together, also need to know whether a change
opens or closes, so events in gross accounts carry a ``PositionEffect``;
``OFFSET`` events close long and short together.

Two clocks are kept apart: ``occurred_at`` (when the change took economic
effect, which orders the replay) and ``recorded_at`` (when the ledger learned
of it, used to answer "what did we know at ...").

Once :meth:`PositionLedger.complete_expiry` succeeds for a contract, every
account is flat in it and no further event in that contract is accepted, so
a non-zero holding can never reappear after expiry processing.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal

from ...base.types import InstrumentReference
from ..base import FuturesHolding, FuturesInstrument, FuturesTrade
from ..enums import (
    AccountType,
    FinalSettlementStyle,
    HoldingStatus,
    ListingStatus,
    PositionEffect,
    PositionEventKind,
    TradeSide,
)
from ..exceptions import (
    FuturesHoldingError,
    FuturesValidationError,
    InvalidFuturesQuantityError,
)
from ..identifiers import AccountId, TradeId
from ..types import exact_decimal

__all__ = [
    "ExpiryCompletion",
    "ExpiryReopening",
    "PositionEvent",
    "PositionLedger",
    "ReplayStep",
    "replay_events",
]

_ALL_KNOWN = datetime.max.replace(tzinfo=UTC)

_PRICED = frozenset({
    PositionEventKind.TRADE,
    PositionEventKind.TRANSFER_OUT,
    PositionEventKind.TRANSFER_IN,
    PositionEventKind.EXCHANGE_FOR_RELATED,
    PositionEventKind.DELIVERY_ASSIGNMENT,
    PositionEventKind.OPTION_EXERCISE,
    PositionEventKind.CASH_EXPIRY,
    PositionEventKind.CASCADE_OUT,
    PositionEventKind.CASCADE_IN,
    PositionEventKind.EARLY_TERMINATION,
})
_CLOSING_ONLY = frozenset({PositionEventKind.DELIVERY_ASSIGNMENT, PositionEventKind.CASH_EXPIRY,
                           PositionEventKind.TRANSFER_OUT, PositionEventKind.CASCADE_OUT,
                           PositionEventKind.EARLY_TERMINATION})


def _aware(value, name) -> datetime:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise FuturesValidationError(f"{name} must be a timezone-aware datetime")
    return value


@dataclass(frozen=True, slots=True, kw_only=True)
class PositionEvent:
    """One change to one account's position in one listed contract."""

    event_id: str
    kind: PositionEventKind
    account_id: AccountId
    instrument: FuturesInstrument
    occurred_at: datetime
    recorded_at: datetime
    contracts: int = 0  # signed net change: + buys/receives, - sells/gives up
    effect: PositionEffect | None = None  # gross accounts: open or close
    offset_contracts: int = 0  # OFFSET: contracts closed on each side
    price: Decimal | None = None
    reverses: str | None = None  # REVERSAL: the event undone
    trade_id: TradeId | None = None
    counterparty_account: AccountId | None = None  # transfers
    related: InstrumentReference | None = None  # EFR related leg, or the exercised option
    obligation_ids: tuple[str, ...] = ()  # delivery obligations created by an assignment
    note: str = ""

    def __post_init__(self):
        if not isinstance(self.event_id, str) or not self.event_id.strip():
            raise FuturesValidationError("event_id is required")
        kind = PositionEventKind(self.kind)
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "account_id", AccountId(self.account_id))
        if not isinstance(self.instrument, FuturesInstrument):
            raise FuturesValidationError("A position event is in a listed FuturesInstrument")
        _aware(self.occurred_at, "occurred_at")
        _aware(self.recorded_at, "recorded_at")
        if self.recorded_at < self.occurred_at:
            raise FuturesValidationError(f"Event {self.event_id} is recorded before it occurred")
        if self.effect is not None:
            object.__setattr__(self, "effect", PositionEffect(self.effect))
        for name in ("contracts", "offset_contracts"):
            if type(getattr(self, name)) is not int:
                raise InvalidFuturesQuantityError(f"{name} is a whole number of contracts")
        if self.trade_id is not None:
            object.__setattr__(self, "trade_id", TradeId(self.trade_id))
        if self.counterparty_account is not None:
            object.__setattr__(self, "counterparty_account", AccountId(self.counterparty_account))
        object.__setattr__(self, "obligation_ids", tuple(self.obligation_ids))
        if self.related is not None and not isinstance(self.related, InstrumentReference):
            raise FuturesValidationError("related must be an InstrumentReference")
        if kind is PositionEventKind.REVERSAL:
            if not self.reverses or self.contracts or self.offset_contracts or self.price is not None:
                raise FuturesValidationError("A reversal names the event it undoes and carries no change of its own")
            return
        if self.reverses is not None:
            raise FuturesValidationError("Only a reversal undoes another event")
        if kind is PositionEventKind.OFFSET:
            if self.contracts or self.offset_contracts <= 0 or self.price is not None:
                raise InvalidFuturesQuantityError("An offset closes a positive number of contracts on each side")
            return
        if self.offset_contracts:
            raise InvalidFuturesQuantityError("Only an offset closes both sides")
        if not self.contracts:
            raise InvalidFuturesQuantityError(f"Event {self.event_id} changes no contracts")
        if self.price is None:
            raise FuturesValidationError(f"A {kind.value} event is at a stated price")
        object.__setattr__(self, "price", exact_decimal(self.price, "price"))
        if kind in _CLOSING_ONLY and self.effect is PositionEffect.OPEN:
            raise FuturesValidationError(f"A {kind.value} event only closes contracts")
        if kind in (PositionEventKind.TRANSFER_IN, PositionEventKind.CASCADE_IN) and self.effect is PositionEffect.CLOSE:
            raise FuturesValidationError(f"A {kind.value} event opens contracts")
        if kind in (PositionEventKind.TRANSFER_OUT, PositionEventKind.TRANSFER_IN) and self.counterparty_account is None:
            raise FuturesValidationError("A transfer names the other account")
        if kind in (PositionEventKind.EXCHANGE_FOR_RELATED, PositionEventKind.OPTION_EXERCISE,
                    PositionEventKind.CASCADE_IN) and self.related is None:
            raise FuturesValidationError(f"A {kind.value} event references its linked instrument")
        if kind is PositionEventKind.DELIVERY_ASSIGNMENT and not self.obligation_ids:
            raise FuturesValidationError("A delivery assignment creates at least one delivery obligation")

    @property
    def instrument_id(self):
        return self.instrument.instrument_id

    @property
    def is_priced(self) -> bool:
        return self.kind in _PRICED


@dataclass(frozen=True, slots=True, kw_only=True)
class ReplayStep:
    """One effective event and the gross position after it."""

    event: PositionEvent
    long_change: int
    short_change: int
    long_after: int
    short_after: int

    @property
    def net_after(self) -> int:
        return self.long_after - self.short_after


@dataclass(frozen=True, slots=True, kw_only=True)
class ExpiryCompletion:
    """Expiry processing finished for a contract: every account was flat."""

    instrument_id: str
    completed_at: datetime


@dataclass(frozen=True, slots=True, kw_only=True)
class ExpiryReopening:
    """A controlled reopening of completed expiry processing, e.g. to book a late bust.

    The completion it reopens stays in the record. Events are accepted again
    until :meth:`PositionLedger.complete_expiry` succeeds once more, which
    again requires every account to be flat.
    """

    instrument_id: str
    reopened_at: datetime
    reason: str
    authorised_by: str

    def __post_init__(self):
        _aware(self.reopened_at, "reopened_at")
        if not self.reason.strip() or not self.authorised_by.strip():
            raise FuturesValidationError("Reopening expiry states a reason and who authorised it")


def _step(account_type: AccountType, long: int, short: int, event: PositionEvent) -> tuple[int, int]:
    if event.kind is PositionEventKind.OFFSET:
        if account_type is AccountType.NET:
            raise FuturesHoldingError("A net account offsets automatically; explicit offsets are for gross accounts")
        return long - event.offset_contracts, short - event.offset_contracts
    if account_type is AccountType.NET:
        before = long - short
        net = before + event.contracts
        if (event.kind in _CLOSING_ONLY or event.effect is PositionEffect.CLOSE) and (
                abs(net) >= abs(before) or net * before < 0):
            raise FuturesHoldingError(
                f"{event.kind.value} event {event.event_id} only closes contracts; account {event.account_id} "
                f"holds {before} net")
        return max(net, 0), max(-net, 0)
    if event.effect is None:
        raise FuturesHoldingError(f"Event {event.event_id} in a gross account must say whether it opens or closes")
    buying = event.contracts > 0
    size = abs(event.contracts)
    if event.effect is PositionEffect.OPEN:
        return (long + size, short) if buying else (long, short + size)
    return (long, short - size) if buying else (long - size, short)


def replay_events(events: Iterable[PositionEvent], account_type: AccountType) -> tuple[ReplayStep, ...]:
    """Replay one account's events in one contract, ignoring reversed events and the reversals themselves."""
    events = list(events)
    reversed_ids = {e.reverses for e in events if e.kind is PositionEventKind.REVERSAL}
    order = {e.event_id: index for index, e in enumerate(events)}
    effective = sorted((e for e in events if e.kind is not PositionEventKind.REVERSAL and e.event_id not in reversed_ids),
                       key=lambda e: (e.occurred_at, order[e.event_id]))
    long = short = 0
    steps = []
    for event in effective:
        new_long, new_short = _step(account_type, long, short, event)
        if new_long < 0 or new_short < 0:
            raise FuturesHoldingError(
                f"Event {event.event_id} closes more contracts than account {event.account_id} holds "
                f"({long} long, {short} short)")
        steps.append(ReplayStep(event=event, long_change=new_long - long, short_change=new_short - short,
                                long_after=new_long, short_after=new_short))
        long, short = new_long, new_short
    return tuple(steps)


@dataclass(frozen=True, slots=True)
class PositionLedger:
    """An append-only record of position events across accounts and contracts.

    Every method that records something returns a new ledger; existing
    events are never changed. ``accounts`` maps each account to its type.
    """

    accounts: tuple[tuple[AccountId, AccountType], ...] = ()
    events: tuple[PositionEvent, ...] = ()
    completed_expiries: tuple[ExpiryCompletion, ...] = ()
    expiry_reopenings: tuple[ExpiryReopening, ...] = ()

    def __post_init__(self):
        accounts = tuple(sorted(((AccountId(a), AccountType(t)) for a, t in dict(self.accounts).items()),
                                key=lambda pair: str(pair[0])))
        object.__setattr__(self, "accounts", accounts)

    # ---- accounts

    @classmethod
    def with_accounts(cls, accounts: Mapping) -> PositionLedger:
        return cls(accounts=tuple(dict(accounts).items()))

    def open_account(self, account_id, account_type: AccountType | str = AccountType.NET) -> PositionLedger:
        account_id = AccountId(account_id)
        if account_id in dict(self.accounts):
            raise FuturesValidationError(f"Account {account_id} is already open")
        return replace(self, accounts=(*self.accounts, (account_id, AccountType(account_type))))

    def account_type(self, account_id) -> AccountType:
        try:
            return dict(self.accounts)[AccountId(account_id)]
        except KeyError:
            raise FuturesValidationError(f"Account {account_id} is not open in this ledger") from None

    # ---- reading

    def event(self, event_id: str) -> PositionEvent:
        for event in self.events:
            if event.event_id == event_id:
                return event
        raise FuturesValidationError(f"No event {event_id}")

    def history(self, account_id=None, instrument_id=None, *, known_at: datetime | None = None
                ) -> tuple[PositionEvent, ...]:
        """Every event as recorded, reversals included, optionally filtered."""
        return tuple(e for e in self.events
                     if (account_id is None or e.account_id == AccountId(account_id))
                     and (instrument_id is None or str(e.instrument_id) == str(instrument_id))
                     and (known_at is None or e.recorded_at <= known_at))

    def replay(self, account_id, instrument_id, *, as_of: datetime | None = None,
               known_at: datetime | None = None) -> tuple[ReplayStep, ...]:
        """The effective events up to ``as_of`` as known at ``known_at`` (default: ``as_of``)."""
        known_at = known_at if known_at is not None else as_of
        events = [e for e in self.history(account_id, instrument_id, known_at=known_at)
                  if as_of is None or e.occurred_at <= as_of or e.kind is PositionEventKind.REVERSAL]
        return replay_events(events, self.account_type(account_id))

    def accounts_in(self, instrument_id) -> tuple[AccountId, ...]:
        return tuple(sorted({e.account_id for e in self.events if str(e.instrument_id) == str(instrument_id)},
                            key=str))

    def expiry_completed(self, instrument_id, as_of: datetime | None = None) -> ExpiryCompletion | None:
        """The completion in force at ``as_of`` (latest when omitted), unless a later reopening lifted it."""
        marks = [(c.completed_at, 1, c) for c in self.completed_expiries if c.instrument_id == str(instrument_id)]
        marks += [(r.reopened_at, 2, r) for r in self.expiry_reopenings if r.instrument_id == str(instrument_id)]
        marks = [m for m in marks if as_of is None or m[0] <= as_of]
        if not marks:
            return None
        latest = max(marks, key=lambda m: (m[0], m[1]))[2]
        return latest if isinstance(latest, ExpiryCompletion) else None

    def expiry_history(self, instrument_id) -> tuple[ExpiryCompletion | ExpiryReopening, ...]:
        """Every completion and reopening for a contract, in time order."""
        records = [c for c in self.completed_expiries if c.instrument_id == str(instrument_id)]
        records += [r for r in self.expiry_reopenings if r.instrument_id == str(instrument_id)]
        return tuple(sorted(records, key=lambda r: getattr(r, "completed_at", None) or r.reopened_at))

    def reopen_expiry(self, instrument: FuturesInstrument, *, at: datetime, reason: str,
                      authorised_by: str) -> PositionLedger:
        """Reopen completed expiry processing so a late bust or correction can be booked."""
        done = self.expiry_completed(instrument.instrument_id)
        if done is None:
            raise FuturesValidationError(f"Expiry for {instrument.instrument_id} is not complete")
        if at < done.completed_at:
            raise FuturesValidationError("Expiry is reopened after it was completed")
        return replace(self, expiry_reopenings=(*self.expiry_reopenings, ExpiryReopening(
            instrument_id=str(instrument.instrument_id), reopened_at=at, reason=reason,
            authorised_by=authorised_by)))

    def holding(self, account_id, instrument: FuturesInstrument, as_of: datetime, *,
                known_at: datetime | None = None, holding_id=None) -> FuturesHolding:
        """The holding recalculated from the ledger at ``as_of``."""
        steps = self.replay(account_id, instrument.instrument_id, as_of=as_of, known_at=known_at)
        long, short = (steps[-1].long_after, steps[-1].short_after) if steps else (0, 0)
        expired = -sum(s.long_change - s.short_change for s in steps if s.event.kind is PositionEventKind.CASH_EXPIRY)
        if self.expiry_completed(instrument.instrument_id, as_of) is not None:
            status = HoldingStatus.EXPIRED
        elif not (long or short):
            status = HoldingStatus.EXPIRED if expired else HoldingStatus.FLAT
        else:
            last = instrument.last_trading_date
            past_trading = last is not None and as_of.date() > last
            status = HoldingStatus.IN_DELIVERY if past_trading and instrument.settlement_terms.deliverable \
                else HoldingStatus.OPEN
        return FuturesHolding(holding_id=holding_id or f"{account_id}:{instrument.instrument_id}",
                              account_id=account_id, instrument=instrument, as_of=as_of, long_contracts=long,
                              short_contracts=short, status=status, expired_contracts=expired)

    # ---- appending

    def append(self, *events: PositionEvent) -> PositionLedger:
        """A new ledger with ``events`` added, after checking every affected position still replays."""
        known = {e.event_id for e in self.events}
        reversed_ids = {e.reverses for e in self.events if e.kind is PositionEventKind.REVERSAL}
        combined = list(self.events)
        for event in events:
            if not isinstance(event, PositionEvent):
                raise FuturesValidationError("Only PositionEvent records can be appended")
            if event.event_id in known:
                raise FuturesValidationError(f"Event id {event.event_id} is already used")
            self.account_type(event.account_id)
            done = self.expiry_completed(event.instrument_id)
            if done is not None:
                raise FuturesHoldingError(
                    f"Expiry processing for {event.instrument_id} completed at {done.completed_at.isoformat()}; "
                    "no further position events are accepted unless expiry is reopened")
            if event.kind is PositionEventKind.REVERSAL:
                target = next((e for e in combined if e.event_id == event.reverses), None)
                if target is None:
                    raise FuturesValidationError(f"Reversal {event.event_id} names unknown event {event.reverses}")
                if target.kind is PositionEventKind.REVERSAL:
                    raise FuturesValidationError("A reversal cannot itself be reversed; record a new event instead")
                if target.event_id in reversed_ids:
                    raise FuturesValidationError(f"Event {target.event_id} is already reversed")
                if target.account_id != event.account_id or target.instrument_id != event.instrument_id:
                    raise FuturesValidationError("A reversal is in the same account and contract as its target")
                reversed_ids.add(target.event_id)
            known.add(event.event_id)
            combined.append(event)
        ledger = replace(self, events=tuple(combined))
        for account, instrument_id in {(e.account_id, str(e.instrument_id)) for e in events}:
            ledger.replay(account, instrument_id)
        return ledger

    def _effect(self, account_id, given):
        if self.account_type(account_id) is AccountType.NET:
            return given
        return PositionEffect(given) if given is not None else PositionEffect.OPEN

    def record_trade(self, trade: FuturesTrade, *, recorded_at: datetime | None = None, effect=None,
                     event_id: str | None = None) -> PositionLedger:
        """Book an execution. In a gross account it opens unless ``effect="close"``."""
        return self.append(self._trade_event(trade, recorded_at=recorded_at, effect=effect, event_id=event_id))

    def _trade_event(self, trade, *, recorded_at, effect, event_id, kind=PositionEventKind.TRADE, related=None,
                     occurred_at=None):
        if not isinstance(trade, FuturesTrade):
            raise FuturesValidationError("Expected a FuturesTrade")
        occurred = occurred_at or trade.executed_at
        return PositionEvent(event_id=event_id or str(trade.trade_id), kind=kind, account_id=trade.account_id,
                             instrument=trade.instrument, occurred_at=occurred,
                             recorded_at=recorded_at or occurred, contracts=trade.signed_contracts,
                             effect=self._effect(trade.account_id, effect), price=trade.price,
                             trade_id=trade.trade_id, related=related)

    def bust(self, event_id: str, *, reversal_id: str, recorded_at: datetime, reason: str = "") -> PositionLedger:
        """Undo ``event_id`` entirely. The original stays in the history."""
        target = self.event(event_id)
        return self.append(PositionEvent(event_id=reversal_id, kind=PositionEventKind.REVERSAL,
                                         account_id=target.account_id, instrument=target.instrument,
                                         occurred_at=recorded_at, recorded_at=recorded_at, reverses=event_id,
                                         note=reason or "bust"))

    def correct(self, event_id: str, replacement: FuturesTrade | PositionEvent, *, reversal_id: str,
                recorded_at: datetime, replacement_id: str | None = None, effect=None) -> PositionLedger:
        """Reverse ``event_id`` and add ``replacement`` in its place, in one append."""
        target = self.event(event_id)
        reversal = PositionEvent(event_id=reversal_id, kind=PositionEventKind.REVERSAL, account_id=target.account_id,
                                 instrument=target.instrument, occurred_at=recorded_at, recorded_at=recorded_at,
                                 reverses=event_id, note="correction")
        if isinstance(replacement, FuturesTrade):
            replacement = self._trade_event(
                replacement, recorded_at=recorded_at, event_id=replacement_id or f"{event_id}.c{len(self.events)}",
                effect=effect if effect is not None else target.effect, kind=target.kind, related=target.related)
        if replacement.account_id != target.account_id or replacement.instrument_id != target.instrument_id:
            raise FuturesValidationError("A correction stays in the account and contract it corrects")
        _refuse_trading_while_suspended(replacement)
        return self.append(reversal, replacement)

    def record_efr(self, efr, *, recorded_at: datetime | None = None, effect=None,
                   event_id: str | None = None) -> PositionLedger:
        """Book the futures leg of an exchange for related position, linked to its related leg."""
        return self.append(self._trade_event(
            efr.futures_trade, recorded_at=recorded_at, effect=effect, event_id=event_id or str(efr.efr_id),
            kind=PositionEventKind.EXCHANGE_FOR_RELATED, related=efr.related.reference))

    def record_exercise(self, *, event_id: str, account_id, instrument: FuturesInstrument, contracts: int,
                        strike, option: InstrumentReference, occurred_at: datetime,
                        recorded_at: datetime | None = None, effect=None) -> PositionLedger:
        """Contracts opened by an option exercise or assignment, at the strike.

        ``contracts`` is signed: +n for a long call exercised or a short put
        assigned, -n for the reverse. The option lives in the Options family
        and is referenced, not imported.
        """
        return self.append(PositionEvent(
            event_id=event_id, kind=PositionEventKind.OPTION_EXERCISE, account_id=account_id, instrument=instrument,
            occurred_at=occurred_at, recorded_at=recorded_at or occurred_at, contracts=contracts,
            effect=self._effect(account_id, effect), price=strike, related=option))

    def record_assignment(self, *, event_id: str, account_id, instrument: FuturesInstrument, contracts: int,
                          obligation_ids: Iterable[str], price, occurred_at: datetime,
                          recorded_at: datetime | None = None, side: TradeSide | str | None = None
                          ) -> PositionLedger:
        """Remove ``contracts`` contracts that went to delivery, creating the named delivery obligations.

        ``side`` is the side being delivered against (``buy`` for a long
        taking delivery); it defaults to the only open side.
        """
        if type(contracts) is not int or contracts <= 0:
            raise InvalidFuturesQuantityError("An assignment is for a positive whole number of contracts")
        if not instrument.settlement_terms.deliverable:
            raise FuturesValidationError(f"{instrument.instrument_id} is cash-settled; nothing is assigned")
        holding = self.holding(account_id, instrument, occurred_at)
        if side is None:
            if holding.long_contracts and holding.short_contracts:
                raise FuturesHoldingError("The account holds both sides; state which side is assigned")
            side = TradeSide.BUY if holding.long_contracts else TradeSide.SELL
        side = TradeSide(side)
        held = holding.long_contracts if side is TradeSide.BUY else holding.short_contracts
        if contracts > held:
            raise FuturesHoldingError(f"Account {account_id} holds {held} {side.value} contracts; "
                                      f"{contracts} cannot be assigned")
        return self.append(PositionEvent(
            event_id=event_id, kind=PositionEventKind.DELIVERY_ASSIGNMENT, account_id=account_id,
            instrument=instrument, occurred_at=occurred_at, recorded_at=recorded_at or occurred_at,
            contracts=-side.sign * contracts, effect=self._effect(account_id, PositionEffect.CLOSE), price=price,
            obligation_ids=tuple(obligation_ids)))

    # ---- expiry

    def process_cash_expiry(self, instrument: FuturesInstrument, *, price, at: datetime,
                            recorded_at: datetime | None = None, prefix: str = "EXP") -> PositionLedger:
        """Close every remaining contract in ``instrument`` at the final settlement price.

        Only for contracts that settle in cash (directly, or as the elective
        default). Deliverable contracts leave through assignment.
        """
        terms = instrument.settlement_terms
        outcome = terms.elective_default if terms.final_settlement is FinalSettlementStyle.ELECTIVE \
            else terms.final_settlement
        if outcome is not FinalSettlementStyle.CASH:
            raise FuturesValidationError(f"{instrument.instrument_id} settles physically; contracts leave by assignment")
        events = []
        for account in self.accounts_in(instrument.instrument_id):
            holding = self.holding(account, instrument, at, known_at=recorded_at or at)
            for size, side in ((holding.long_contracts, "L"), (holding.short_contracts, "S")):
                if size:
                    events.append(PositionEvent(
                        event_id=f"{prefix}:{instrument.instrument_id}:{account}:{side}",
                        kind=PositionEventKind.CASH_EXPIRY, account_id=account, instrument=instrument,
                        occurred_at=at, recorded_at=recorded_at or at, contracts=-size if side == "L" else size,
                        effect=self._effect(account, PositionEffect.CLOSE), price=price, note="final settlement"))
        return self.append(*events) if events else self

    def open_holdings(self, instrument: FuturesInstrument, as_of: datetime) -> tuple[FuturesHolding, ...]:
        """Holdings with contracts in ``instrument`` at ``as_of``, using everything recorded so far."""
        holdings = (self.holding(a, instrument, as_of, known_at=_ALL_KNOWN)
                    for a in self.accounts_in(instrument.instrument_id))
        return tuple(h for h in holdings if h.long_contracts or h.short_contracts)

    def complete_expiry(self, instrument: FuturesInstrument, *, at: datetime) -> PositionLedger:
        """Finish expiry processing. Refused while any account still holds contracts."""
        _aware(at, "at")
        if self.expiry_completed(instrument.instrument_id) is not None:
            raise FuturesValidationError(f"Expiry for {instrument.instrument_id} is already complete")
        latest = max((e.occurred_at for e in self.events if e.instrument_id == instrument.instrument_id),
                     default=at)
        open_ = self.open_holdings(instrument, max(at, latest))
        if open_:
            detail = ", ".join(f"{h.account_id} ({h.long_contracts} long, {h.short_contracts} short)" for h in open_)
            raise FuturesHoldingError(
                f"Expiry for {instrument.instrument_id} cannot complete with open holdings: {detail}. "
                "Cash contracts close through process_cash_expiry; deliverable ones through record_assignment")
        return replace(self, completed_expiries=(
            *self.completed_expiries, ExpiryCompletion(instrument_id=str(instrument.instrument_id), completed_at=at)))


_TRADING_KINDS = frozenset({PositionEventKind.TRADE, PositionEventKind.EXCHANGE_FOR_RELATED})


def _refuse_trading_while_suspended(event: PositionEvent) -> None:
    """A correction may fix a trade made before a suspension, but never move one into it.

    Busts stay allowed during a suspension: they only remove a trade that was already executed.
    """
    if event.kind not in _TRADING_KINDS:
        return
    from ..classification import listing_status

    day = event.occurred_at.date()
    if listing_status(event.instrument.lifecycle, day) is ListingStatus.SUSPENDED:
        raise FuturesValidationError(f"{event.instrument_id} is suspended on {day}; a correction cannot place a "
                                     f"trade inside the suspension (a bust of the original is still accepted)")
