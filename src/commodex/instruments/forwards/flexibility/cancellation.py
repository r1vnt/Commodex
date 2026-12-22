"""Contractual cancellation rights.

A right fixes who may cancel, from when until when, with what notice, and
whether partial cancellation is allowed. A valid notice cancels the
deliveries that start on or after its effective time (through the shared
lifecycle obligation status) and, for a partial cancellation, yields the
quantities-ledger amendment that records it. Any cancellation fee is a
payoff or cashflow referenced by ``fee_reference``, not computed here.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from ...specifications.identifiers import _text
from ..delivery.failures import cancel
from ..delivery.physical import ForwardDelivery
from ..exceptions import ForwardValidationError
from ..quantities.adjustments import QuantityAmendment, QuantityAmendmentKind
from ..quantities.fixed import QuantityAmount
from .rights import RightStatus, aware

__all__ = ["CancellationNotice", "CancellationOutcome", "CancellationRight", "apply_cancellation",
           "resolve_cancellation"]


@dataclass(frozen=True, slots=True)
class CancellationRight:
    right_id: str
    holder: str
    notice: timedelta
    exercisable_from: datetime
    exercisable_until: datetime
    partial_allowed: bool = False
    fee_reference: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "right_id", _text(self.right_id, "right_id"))
        object.__setattr__(self, "holder", _text(self.holder, "holder"))
        if aware(self.exercisable_until, "exercisable_until") <= aware(self.exercisable_from, "exercisable_from"):
            raise ForwardValidationError("The cancellation window must end after it starts")
        if self.notice < timedelta():
            raise ForwardValidationError("Notice cannot be negative")


@dataclass(frozen=True, slots=True)
class CancellationNotice:
    notice_id: str
    right_id: str
    party: str
    given_at: datetime
    effective_at: datetime
    quantity: QuantityAmount | None = None
    period: str | None = None

    def __post_init__(self):
        aware(self.given_at, "given_at")
        aware(self.effective_at, "effective_at")


@dataclass(frozen=True, slots=True)
class CancellationOutcome:
    right: CancellationRight
    status: RightStatus
    notice: CancellationNotice | None
    history: tuple[tuple[CancellationNotice, str], ...]

    def amendment(self, *, amendment_id: str) -> QuantityAmendment | None:
        """For a partial cancellation, the ledger amendment that records it."""
        if self.notice is None or self.notice.quantity is None:
            return None
        return QuantityAmendment(amendment_id, QuantityAmendmentKind.PARTIAL_TERMINATION,
                                 self.notice.period or "total", self.notice.quantity, self.notice.effective_at,
                                 reason=f"cancellation right {self.right.right_id}")


def resolve_cancellation(right: CancellationRight, notices: Iterable[CancellationNotice], *,
                         as_of: datetime) -> CancellationOutcome:
    """The first valid notice known at ``as_of`` exercises the right; it cannot be exercised twice."""
    as_of = aware(as_of, "as_of")
    accepted, history = None, []
    for notice in sorted((n for n in notices if n.right_id == right.right_id and n.given_at <= as_of),
                         key=lambda n: n.given_at):
        reason = ""
        if accepted is not None:
            reason = "the right has already been exercised"
        elif notice.party != right.holder:
            reason = f"only {right.holder} may cancel"
        elif not right.exercisable_from <= notice.given_at <= right.exercisable_until:
            reason = "given outside the exercise window"
        elif notice.effective_at < notice.given_at + right.notice:
            reason = "insufficient notice"
        elif notice.quantity is not None and not right.partial_allowed:
            reason = "partial cancellation is not allowed"
        history.append((notice, reason))
        if not reason:
            accepted = notice
    if accepted is not None:
        status = RightStatus.PARTIALLY_EXERCISED if accepted.quantity is not None else RightStatus.EXERCISED
    elif as_of < right.exercisable_from:
        status = RightStatus.NOT_YET_OPEN
    elif as_of <= right.exercisable_until:
        status = RightStatus.OPEN
    else:
        status = RightStatus.EXPIRED
    return CancellationOutcome(right, status, accepted, tuple(history))


def apply_cancellation(outcome: CancellationOutcome, deliveries: Iterable[ForwardDelivery]) -> tuple[ForwardDelivery, ...]:
    """Cancel every delivery whose window starts at or after the effective time (full cancellation)."""
    if outcome.notice is None or outcome.notice.quantity is not None:
        raise ForwardValidationError("Only an accepted full cancellation cancels deliveries")
    effective = outcome.notice.effective_at
    reason = f"cancelled under right {outcome.right.right_id}"
    return tuple(cancel(d, at=effective, reason=reason) if d.obligation.window.start >= effective else d
                 for d in deliveries)
