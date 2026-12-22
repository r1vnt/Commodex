"""Quantity elections: a party's contractual right to choose a quantity within limits.

The package records supplied decisions and checks them against the right
(holder, deadline, range, step, amendment and cancellation rules). Choosing
an optimal quantity is left to option and optimisation code. Before the
deadline a right with no valid election is pending; after it, the default
applies if the contract has one, otherwise the right has lapsed and the
quantity stays unresolved.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from .fixed import QuantityAmount
from .variable import QuantityRange

__all__ = [
    "ElectionStatus",
    "QuantityElection",
    "QuantityElectionOutcome",
    "QuantityElectionResult",
    "QuantityElectionRight",
    "resolve_quantity_election",
]


def _aware(value, name):
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ForwardValidationError(f"{name} must be a timezone-aware datetime")
    return value


@dataclass(frozen=True, slots=True)
class QuantityElectionRight:
    right_id: str
    holder: str
    deadline: datetime
    limits: QuantityRange
    default: QuantityAmount | None = None
    amendable: bool = False
    cancellable: bool = False

    def __post_init__(self):
        object.__setattr__(self, "right_id", _text(self.right_id, "right_id"))
        object.__setattr__(self, "holder", _text(self.holder, "holder"))
        _aware(self.deadline, "deadline")
        if not isinstance(self.limits, QuantityRange):
            raise ForwardValidationError("limits must be a QuantityRange")
        if self.default is not None:
            self.limits.check(self.default)


@dataclass(frozen=True, slots=True)
class QuantityElection:
    """A party's election under a right. ``quantity=None`` cancels an earlier election."""

    election_id: str
    right_id: str
    party: str
    made_at: datetime
    quantity: QuantityAmount | None = None

    def __post_init__(self):
        object.__setattr__(self, "election_id", _text(self.election_id, "election_id"))
        object.__setattr__(self, "right_id", _text(self.right_id, "right_id"))
        object.__setattr__(self, "party", _text(self.party, "party"))
        _aware(self.made_at, "made_at")
        if self.quantity is not None and not isinstance(self.quantity, QuantityAmount):
            raise ForwardValidationError("An elected quantity must be a QuantityAmount")


class ElectionStatus(str, Enum):
    PENDING = "pending"
    ELECTED = "elected"
    DEFAULTED = "defaulted"
    LAPSED = "lapsed"


@dataclass(frozen=True, slots=True)
class QuantityElectionOutcome:
    election: QuantityElection
    accepted: bool
    reason: str = ""


@dataclass(frozen=True, slots=True)
class QuantityElectionResult:
    right: QuantityElectionRight
    status: ElectionStatus
    quantity: QuantityAmount | None
    election: QuantityElection | None
    history: tuple[QuantityElectionOutcome, ...]

    @property
    def bounds(self) -> tuple[QuantityAmount, QuantityAmount]:
        """The possible quantity: the decided value twice, or the right's limits while open."""
        if self.quantity is not None:
            return self.quantity, self.quantity
        return self.right.limits.minimum, self.right.limits.maximum


def resolve_quantity_election(right: QuantityElectionRight, elections: Iterable[QuantityElection], *,
                              as_of: datetime) -> QuantityElectionResult:
    """Apply the elections known at ``as_of`` to ``right``."""
    as_of = _aware(as_of, "as_of")
    known = sorted((e for e in elections if e.right_id == right.right_id and e.made_at <= as_of),
                   key=lambda e: (e.made_at, e.election_id))
    current, outcomes = None, []
    for election in known:
        reason = ""
        if election.party != right.holder:
            reason = f"only {right.holder} holds this election"
        elif election.made_at > right.deadline:
            reason = "made after the election deadline"
        elif election.quantity is None:
            if current is None:
                reason = "nothing to cancel"
            elif not right.cancellable:
                reason = "the election cannot be cancelled"
        elif current is not None and not right.amendable:
            reason = "the election cannot be amended"
        elif right.limits.violation(election.quantity):
            reason = right.limits.violation(election.quantity)
        outcomes.append(QuantityElectionOutcome(election, not reason, reason))
        if not reason:
            current = None if election.quantity is None else election
    if current is not None:
        return QuantityElectionResult(right, ElectionStatus.ELECTED, current.quantity, current, tuple(outcomes))
    if as_of < right.deadline:
        return QuantityElectionResult(right, ElectionStatus.PENDING, None, None, tuple(outcomes))
    if right.default is not None:
        return QuantityElectionResult(right, ElectionStatus.DEFAULTED, right.default, None, tuple(outcomes))
    return QuantityElectionResult(right, ElectionStatus.LAPSED, None, None, tuple(outcomes))
