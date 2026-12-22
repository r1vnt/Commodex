"""Common building blocks for contractual choice rights.

A right says who may choose, among what, from when and until when, and
whether a choice can be changed. Elections are supplied records: this
package validates them and reports the outcome, it never chooses. Every
election, accepted or rejected (with its reason), stays in the history.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError

__all__ = [
    "ChoiceElection",
    "ChoiceOutcome",
    "ChoiceRight",
    "RightStatus",
    "aware",
    "resolve_choice",
]


def aware(value, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ForwardValidationError(f"{name} must be a timezone-aware datetime")
    return value


class RightStatus(StrEnum):
    NOT_YET_OPEN = "not_yet_open"
    OPEN = "open"
    EXERCISED = "exercised"
    PARTIALLY_EXERCISED = "partially_exercised"
    DEFAULTED = "defaulted"
    LAPSED = "lapsed"
    EXPIRED = "expired"
    CANCELLED = "cancelled"

    @property
    def outstanding(self) -> bool:
        """The right can still be exercised (now or once it opens)."""
        return self in (self.NOT_YET_OPEN, self.OPEN, self.PARTIALLY_EXERCISED)


@dataclass(frozen=True, slots=True)
class ChoiceRight:
    """A right to pick one of ``options`` between ``opens_at`` and ``deadline``."""

    right_id: str
    holder: str
    options: tuple[str, ...]
    deadline: datetime
    opens_at: datetime | None = None
    default: str | None = None
    amendable: bool = False
    max_changes: int | None = None

    def __post_init__(self):
        object.__setattr__(self, "right_id", _text(self.right_id, "right_id"))
        object.__setattr__(self, "holder", _text(self.holder, "holder"))
        options = tuple(dict.fromkeys(_text(o, "option") for o in self.options))
        if not options:
            raise ForwardValidationError("A choice right needs at least one option")
        object.__setattr__(self, "options", options)
        aware(self.deadline, "deadline")
        if self.opens_at is not None and aware(self.opens_at, "opens_at") >= self.deadline:
            raise ForwardValidationError("A right must open before its deadline")
        if self.default is not None and self.default not in options:
            raise ForwardValidationError("The default must be one of the options")
        if self.max_changes is not None and (type(self.max_changes) is not int or self.max_changes < 0):
            raise ForwardValidationError("max_changes must be a non-negative whole number")


@dataclass(frozen=True, slots=True)
class ChoiceElection:
    election_id: str
    right_id: str
    party: str
    made_at: datetime
    choice: str

    def __post_init__(self):
        for name in ("election_id", "right_id", "party", "choice"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
        aware(self.made_at, "made_at")


@dataclass(frozen=True, slots=True)
class ChoiceOutcome:
    right: ChoiceRight
    status: RightStatus
    choice: str | None
    election: ChoiceElection | None
    history: tuple[tuple[ChoiceElection, str], ...]

    @property
    def rejected(self) -> tuple[tuple[ChoiceElection, str], ...]:
        return tuple(item for item in self.history if item[1])

    @property
    def changes(self) -> int:
        """Accepted elections after the first."""
        return max(0, sum(1 for _, reason in self.history if not reason) - 1)


def resolve_choice(right: ChoiceRight, elections: Iterable[ChoiceElection], *, as_of: datetime,
                   check: Callable[[ChoiceElection], str | None] | None = None) -> ChoiceOutcome:
    """Apply the elections known at ``as_of``; ``check`` adds right-specific rules."""
    as_of = aware(as_of, "as_of")
    known = sorted((e for e in elections if e.right_id == right.right_id and e.made_at <= as_of),
                   key=lambda e: (e.made_at, e.election_id))
    current, history, changes = None, [], 0
    for election in known:
        reason = ""
        if election.party != right.holder:
            reason = f"only {right.holder} holds this right"
        elif right.opens_at is not None and election.made_at < right.opens_at:
            reason = "made before the right opened"
        elif election.made_at > right.deadline:
            reason = "made after the deadline"
        elif election.choice not in right.options:
            reason = f"{election.choice} is not an eligible option"
        elif current is not None and not right.amendable:
            reason = "the election cannot be changed"
        elif current is not None and right.max_changes is not None and changes >= right.max_changes:
            reason = f"no more than {right.max_changes} changes are allowed"
        elif check is not None:
            reason = check(election) or ""
        history.append((election, reason))
        if not reason:
            if current is not None:
                changes += 1
            current = election
    if current is not None:
        return ChoiceOutcome(right, RightStatus.EXERCISED, current.choice, current, tuple(history))
    if right.opens_at is not None and as_of < right.opens_at:
        status = RightStatus.NOT_YET_OPEN
    elif as_of <= right.deadline:
        status = RightStatus.OPEN
    elif right.default is not None:
        return ChoiceOutcome(right, RightStatus.DEFAULTED, right.default, None, tuple(history))
    else:
        status = RightStatus.LAPSED
    return ChoiceOutcome(right, status, None, None, tuple(history))
