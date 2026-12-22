"""Timing flexibility: selecting, advancing, delaying and rescheduling delivery.

A :class:`TimingFlexibility` fixes the base delivery window, the outer
window delivery may move within, how far it may be advanced or deferred,
the notice required, how many changes are allowed and the minimum time
between deliveries. :func:`resolve_timing` applies supplied elections in
order and keeps every change, accepted or rejected, in the history.
"""

from __future__ import annotations

import itertools
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from ...specifications.identifiers import _text
from ..delivery.windows import DeliveryWindow
from ..exceptions import ForwardValidationError
from .rights import aware

__all__ = [
    "TimingChange",
    "TimingElection",
    "TimingFlexibility",
    "TimingOutcome",
    "minimum_gap_violations",
    "resolve_timing",
]


class TimingChange(StrEnum):
    SELECT = "select"
    EARLY = "early"
    ACCELERATE = "accelerate"
    DELAY = "delay"
    DEFER = "defer"
    RESCHEDULE = "reschedule"


_EARLIER = {TimingChange.EARLY, TimingChange.ACCELERATE}
_LATER = {TimingChange.DELAY, TimingChange.DEFER}


@dataclass(frozen=True, slots=True)
class TimingFlexibility:
    right_id: str
    holder: str
    base_window: DeliveryWindow
    permitted_window: DeliveryWindow
    notice: timedelta = timedelta()
    max_advance: timedelta | None = None
    max_delay: timedelta | None = None
    max_changes: int | None = None
    minimum_gap: timedelta | None = None
    allowed_changes: frozenset[TimingChange] = frozenset(TimingChange)
    keep_duration: bool = True

    def __post_init__(self):
        object.__setattr__(self, "right_id", _text(self.right_id, "right_id"))
        object.__setattr__(self, "holder", _text(self.holder, "holder"))
        if not self.permitted_window.covers(self.base_window):
            raise ForwardValidationError("The permitted window must contain the base window")
        for name in ("notice", "max_advance", "max_delay", "minimum_gap"):
            value = getattr(self, name)
            if value is not None and value < timedelta():
                raise ForwardValidationError(f"{name} cannot be negative")
        object.__setattr__(self, "allowed_changes", frozenset(TimingChange(c) for c in self.allowed_changes))


@dataclass(frozen=True, slots=True)
class TimingElection:
    election_id: str
    right_id: str
    party: str
    made_at: datetime
    change: TimingChange
    window: DeliveryWindow

    def __post_init__(self):
        for name in ("election_id", "right_id", "party"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
        aware(self.made_at, "made_at")
        object.__setattr__(self, "change", TimingChange(self.change))


@dataclass(frozen=True, slots=True)
class TimingOutcome:
    flexibility: TimingFlexibility
    window: DeliveryWindow
    history: tuple[tuple[TimingElection, str], ...]

    @property
    def changed(self) -> bool:
        return self.window != self.flexibility.base_window

    @property
    def shift(self) -> timedelta:
        """How far delivery moved from the base window start (negative = earlier)."""
        return self.window.start - self.flexibility.base_window.start

    @property
    def rejected(self) -> tuple[tuple[TimingElection, str], ...]:
        return tuple(item for item in self.history if item[1])


def minimum_gap_violations(windows: Sequence[DeliveryWindow], minimum_gap: timedelta) -> tuple[tuple[str, str], ...]:
    """Pairs of consecutive windows closer together than ``minimum_gap``."""
    ordered = sorted(windows, key=lambda w: w.start)
    return tuple((a.window_id, b.window_id) for a, b in itertools.pairwise(ordered)
                 if b.start - a.end < minimum_gap)


def _violation(flex: TimingFlexibility, election: TimingElection, current: DeliveryWindow, changes: int,
               others: Sequence[DeliveryWindow]) -> str:
    new, base = election.window, flex.base_window
    if election.party != flex.holder:
        return f"only {flex.holder} holds this right"
    if election.change not in flex.allowed_changes:
        return f"{election.change.value} is not permitted"
    if flex.max_changes is not None and changes >= flex.max_changes:
        return f"no more than {flex.max_changes} timing changes are allowed"
    cutoff = min(current.start, new.start) - flex.notice
    if election.made_at > cutoff:
        return "made inside the notice period"
    if not flex.permitted_window.covers(new):
        return "the new window falls outside the permitted window"
    if flex.keep_duration and new.duration != base.duration:
        return "the delivery window length cannot change"
    if election.change in _EARLIER and new.start >= current.start:
        return f"{election.change.value} must move delivery earlier"
    if election.change in _LATER and new.start <= current.start:
        return f"{election.change.value} must move delivery later"
    if flex.max_advance is not None and base.start - new.start > flex.max_advance:
        return "advanced further than permitted"
    if flex.max_delay is not None and new.start - base.start > flex.max_delay:
        return "delayed further than permitted"
    if flex.minimum_gap is not None and minimum_gap_violations((*others, new), flex.minimum_gap):
        return "too close to another delivery"
    return ""


def resolve_timing(flex: TimingFlexibility, elections: Iterable[TimingElection], *, as_of: datetime,
                   other_deliveries: Sequence[DeliveryWindow] = ()) -> TimingOutcome:
    """The delivery window in force at ``as_of`` after valid timing elections."""
    as_of = aware(as_of, "as_of")
    current, changes, history = flex.base_window, 0, []
    for election in sorted((e for e in elections if e.right_id == flex.right_id and e.made_at <= as_of),
                           key=lambda e: (e.made_at, e.election_id)):
        reason = _violation(flex, election, current, changes, other_deliveries)
        history.append((election, reason))
        if not reason:
            current, changes = election.window, changes + 1
    return TimingOutcome(flex, current, tuple(history))
