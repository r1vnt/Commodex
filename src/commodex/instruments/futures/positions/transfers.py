"""Moving contracts between accounts at a stated price.

A transfer is two ledger events: ``TRANSFER_OUT`` closes contracts in the
source account and ``TRANSFER_IN`` opens the same contracts in the target,
both at the stated price, so variation from that price onward belongs to the
receiving account. An accepted give-up is a transfer from the executing
broker's account to the target account at the trade price.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from ..base import FuturesInstrument
from ..enums import AccountType, PositionEffect, PositionEventKind
from ..exceptions import (
    FuturesHoldingError,
    FuturesValidationError,
    InvalidFuturesQuantityError,
)
from ..identifiers import AccountId
from ..trading.give_ups import AllocationStatus, GiveUp
from ..types import exact_decimal
from .ledger import PositionEvent, PositionLedger

__all__ = [
    "PositionTransfer",
    "record_transfer",
    "transfer_from_give_up",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class PositionTransfer:
    """``contracts`` (signed: +n moves long contracts, -n short ones) from one account to another."""

    transfer_id: str
    instrument: FuturesInstrument
    from_account: AccountId
    to_account: AccountId
    contracts: int
    price: Decimal
    occurred_at: datetime
    recorded_at: datetime | None = None
    reason: str = ""

    def __post_init__(self):
        object.__setattr__(self, "from_account", AccountId(self.from_account))
        object.__setattr__(self, "to_account", AccountId(self.to_account))
        if self.from_account == self.to_account:
            raise FuturesValidationError("A transfer moves contracts between two different accounts")
        if type(self.contracts) is not int or not self.contracts:
            raise InvalidFuturesQuantityError("A transfer moves a non-zero whole number of contracts")
        object.__setattr__(self, "price", exact_decimal(self.price, "price"))
        if self.recorded_at is None:
            object.__setattr__(self, "recorded_at", self.occurred_at)


def record_transfer(ledger: PositionLedger, transfer: PositionTransfer) -> PositionLedger:
    """Book ``transfer`` after checking the source holds those contracts on that side."""
    holding = ledger.holding(transfer.from_account, transfer.instrument, transfer.occurred_at,
                             known_at=transfer.recorded_at)
    held = holding.long_contracts if transfer.contracts > 0 else holding.short_contracts
    if abs(transfer.contracts) > held:
        side = "long" if transfer.contracts > 0 else "short"
        raise FuturesHoldingError(f"Account {transfer.from_account} holds {held} {side} contracts; "
                                  f"{abs(transfer.contracts)} cannot be transferred")

    def effect(account, value):
        return value if ledger.account_type(account) is AccountType.GROSS else None

    common = {"instrument": transfer.instrument, "occurred_at": transfer.occurred_at,
              "recorded_at": transfer.recorded_at, "price": transfer.price, "note": transfer.reason}
    return ledger.append(
        PositionEvent(event_id=f"{transfer.transfer_id}:out", kind=PositionEventKind.TRANSFER_OUT,
                      account_id=transfer.from_account, contracts=-transfer.contracts,
                      effect=effect(transfer.from_account, PositionEffect.CLOSE),
                      counterparty_account=transfer.to_account, **common),
        PositionEvent(event_id=f"{transfer.transfer_id}:in", kind=PositionEventKind.TRANSFER_IN,
                      account_id=transfer.to_account, contracts=transfer.contracts,
                      effect=effect(transfer.to_account, PositionEffect.OPEN),
                      counterparty_account=transfer.from_account, **common))


def transfer_from_give_up(give_up: GiveUp, *, as_of: datetime, transfer_id: str | None = None) -> PositionTransfer:
    """The transfer an accepted give-up creates: executing account to target account, at the trade price."""
    if give_up.status_at(as_of) is not AllocationStatus.ACCEPTED:
        raise FuturesValidationError(f"Give-up {give_up.give_up_id} is not accepted at {as_of.isoformat()}")
    trade = give_up.trade
    return PositionTransfer(transfer_id=transfer_id or f"{trade.trade_id}-{give_up.give_up_id}",
                            instrument=trade.instrument, from_account=trade.account_id,
                            to_account=give_up.target_account, contracts=trade.side.sign * give_up.contracts,
                            price=trade.price, occurred_at=give_up.decided_at, reason="give-up")
