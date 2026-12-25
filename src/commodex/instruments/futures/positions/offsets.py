"""Offsetting contracts.

In a net account a purchase closes an open short automatically, so there is
nothing to instruct. Gross accounts keep both sides open until told to
offset; :func:`record_offset` closes long and short together. Whether two
trades may offset at all (same contract, account and clearing house, or a
declared exception) is decided by :mod:`..listing.fungibility`.
"""

from __future__ import annotations

from datetime import datetime

from ..base import FuturesInstrument
from ..enums import AccountType, PositionEventKind
from ..exceptions import FuturesHoldingError, InvalidFuturesQuantityError
from ..listing.fungibility import OffsetDecision, can_offset
from .ledger import PositionEvent, PositionLedger

__all__ = [
    "OffsetDecision",
    "can_offset",
    "offset_all",
    "offsettable_contracts",
    "record_offset",
]


def offsettable_contracts(ledger: PositionLedger, account_id, instrument: FuturesInstrument, at: datetime) -> int:
    """Contracts a gross account could offset at ``at``: the smaller of its long and short."""
    holding = ledger.holding(account_id, instrument, at)
    return min(holding.long_contracts, holding.short_contracts)


def record_offset(ledger: PositionLedger, *, offset_id: str, account_id, instrument: FuturesInstrument,
                  contracts: int, occurred_at: datetime, recorded_at: datetime | None = None) -> PositionLedger:
    """Close ``contracts`` long and ``contracts`` short together in a gross account."""
    if ledger.account_type(account_id) is not AccountType.GROSS:
        raise FuturesHoldingError(f"Account {account_id} is a net account; offsets happen automatically")
    if type(contracts) is not int or contracts <= 0:
        raise InvalidFuturesQuantityError("An offset closes a positive whole number of contracts")
    available = offsettable_contracts(ledger, account_id, instrument, occurred_at)
    if contracts > available:
        raise FuturesHoldingError(f"Account {account_id} can offset at most {available} contracts")
    return ledger.append(PositionEvent(
        event_id=offset_id, kind=PositionEventKind.OFFSET, account_id=account_id, instrument=instrument,
        occurred_at=occurred_at, recorded_at=recorded_at or occurred_at, offset_contracts=contracts))


def offset_all(ledger: PositionLedger, *, offset_id: str, account_id, instrument: FuturesInstrument,
               at: datetime) -> PositionLedger:
    """Offset everything the gross account can; unchanged if nothing is offsettable."""
    available = offsettable_contracts(ledger, account_id, instrument, at)
    if not available:
        return ledger
    return record_offset(ledger, offset_id=offset_id, account_id=account_id, instrument=instrument,
                         contracts=available, occurred_at=at)
