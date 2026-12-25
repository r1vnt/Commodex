"""Give-ups: the executing broker, the clearing broker and the allocation status.

A trade executed by one broker can be given up to another to clear, often
split across several client accounts. The clearing broker accepts or rejects
each allocation; until it does, the trade stays with the executing broker, and
an allocation not decided by its deadline lapses back to the executing broker.
Records are immutable: accepting or rejecting returns a new record.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum

from ..base import FuturesTrade
from ..exceptions import FuturesValidationError, InvalidFuturesQuantityError
from ..identifiers import AccountId
from ..references import PartyReference

__all__ = ["AllocationStatus", "GiveUp", "split_give_up"]


class AllocationStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    LAPSED = "lapsed"  # not decided by the deadline: stays with the executing broker


def _aware(value, name):
    if value is not None and (not isinstance(value, datetime) or value.utcoffset() is None):
        raise FuturesValidationError(f"{name} is a timezone-aware datetime")


@dataclass(frozen=True, slots=True, kw_only=True)
class GiveUp:
    """One allocation of (part of) a trade from an executing broker to a clearing broker's account.

    ``contracts`` defaults to the whole trade. ``status`` is the recorded
    decision; :meth:`status_at` also reports a lapse once ``deadline`` has
    passed undecided.
    """

    give_up_id: str
    trade: FuturesTrade
    executing_broker: PartyReference
    clearing_broker: PartyReference
    target_account: AccountId
    requested_at: datetime
    contracts: int | None = None
    deadline: datetime | None = None
    status: AllocationStatus = AllocationStatus.PENDING
    decided_at: datetime | None = None
    reason: str = ""

    def __post_init__(self):
        if not isinstance(self.trade, FuturesTrade):
            raise FuturesValidationError("A give-up allocates a FuturesTrade")
        if not isinstance(self.executing_broker, PartyReference) or not isinstance(self.clearing_broker,
                                                                                   PartyReference):
            raise FuturesValidationError("Brokers are PartyReference records")
        object.__setattr__(self, "target_account", AccountId(self.target_account))
        object.__setattr__(self, "status", AllocationStatus(self.status))
        contracts = self.trade.contracts if self.contracts is None else self.contracts
        if type(contracts) is not int or not 0 < contracts <= self.trade.contracts:
            raise InvalidFuturesQuantityError("A give-up allocates between one contract and the whole trade")
        object.__setattr__(self, "contracts", contracts)
        for name in ("requested_at", "deadline", "decided_at"):
            _aware(getattr(self, name), name)
        if self.status in (AllocationStatus.ACCEPTED, AllocationStatus.REJECTED) and self.decided_at is None:
            raise FuturesValidationError("An accepted or rejected give-up records when it was decided")
        if self.status is AllocationStatus.LAPSED:
            raise FuturesValidationError("A lapse is derived from the deadline, not recorded")

    def status_at(self, as_of: datetime) -> AllocationStatus:
        """The status at ``as_of``: the decision if made by then, else pending or lapsed."""
        if self.decided_at is not None and self.decided_at <= as_of:
            return self.status
        if self.deadline is not None and as_of > self.deadline:
            return AllocationStatus.LAPSED
        return AllocationStatus.PENDING

    def accept(self, at: datetime) -> GiveUp:
        return self._decide(AllocationStatus.ACCEPTED, at, "")

    def reject(self, at: datetime, reason: str) -> GiveUp:
        return self._decide(AllocationStatus.REJECTED, at, reason)

    def _decide(self, status, at, reason) -> GiveUp:
        if self.status is not AllocationStatus.PENDING:
            raise FuturesValidationError(f"Give-up {self.give_up_id} is already {self.status.value}")
        if self.deadline is not None and at > self.deadline:
            raise FuturesValidationError(f"Give-up {self.give_up_id} lapsed at {self.deadline.isoformat()}")
        return replace(self, status=status, decided_at=at, reason=reason)

    def cleared_trade(self, as_of: datetime) -> FuturesTrade:
        """The allocated part of the trade as it clears at ``as_of``.

        Accepted: at the clearing broker in the target account. Otherwise it
        stays with the executing broker.
        """
        trade = self.trade
        if self.status_at(as_of) is AllocationStatus.ACCEPTED:
            return replace(trade, trade_id=f"{trade.trade_id}-{self.give_up_id}", account_id=self.target_account,
                           contracts=self.contracts, cleared_with=self.clearing_broker)
        return replace(trade, trade_id=f"{trade.trade_id}-{self.give_up_id}", contracts=self.contracts,
                       cleared_with=self.executing_broker)


def split_give_up(trade: FuturesTrade, allocations: Mapping, *, executing_broker: PartyReference,
                  clearing_broker: PartyReference, requested_at: datetime, deadline: datetime | None = None
                  ) -> tuple[GiveUp, ...]:
    """Give-ups splitting ``trade`` across accounts (account → contracts); the parts add up to the trade."""
    parts = {AccountId(k): v for k, v in dict(allocations).items()}
    if sum(parts.values()) != trade.contracts:
        raise InvalidFuturesQuantityError(
            f"Allocations total {sum(parts.values())} contracts; the trade is {trade.contracts}")
    return tuple(GiveUp(give_up_id=f"G{index}", trade=trade, executing_broker=executing_broker,
                        clearing_broker=clearing_broker, target_account=account, contracts=contracts,
                        requested_at=requested_at, deadline=deadline)
                 for index, (account, contracts) in enumerate(sorted(parts.items()), start=1))
