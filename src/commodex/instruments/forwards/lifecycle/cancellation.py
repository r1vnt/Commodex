"""Cancellation of a forward: under a contractual right, by mutual agreement, or for a booking error.

Cancelling under a right needs the exercised right (see
``flexibility.cancellation``). Deliveries that start on or after the
cancellation take effect are cancelled; earlier ones, and anything already
settled, are left as they are.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from ...specifications.identifiers import _text
from ..delivery.failures import cancel
from ..exceptions import ForwardValidationError
from ..flexibility.cancellation import CancellationOutcome
from ..flexibility.rights import RightStatus
from .definitions import ForwardEventType, forward_event

__all__ = ["CancellationBasis", "CancellationResult", "ForwardCancellation", "cancel_forward"]


class CancellationBasis(StrEnum):
    CONTRACTUAL_RIGHT = "contractual_right"
    MUTUAL = "mutual"
    BOOKING_ERROR = "booking_error"


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardCancellation:
    cancellation_id: str
    instrument_id: str
    basis: CancellationBasis
    effective_at: datetime
    recorded_at: datetime
    reason: str
    right_outcome: CancellationOutcome | None = None

    def __post_init__(self):
        for name in ("cancellation_id", "instrument_id", "reason"):
            object.__setattr__(self, name, _text(str(getattr(self, name)), name))
        object.__setattr__(self, "basis", CancellationBasis(self.basis))
        for name in ("effective_at", "recorded_at"):
            value = getattr(self, name)
            if not isinstance(value, datetime) or value.tzinfo is None:
                raise ForwardValidationError(f"{name} must be a timezone-aware datetime")
        if self.basis is CancellationBasis.CONTRACTUAL_RIGHT:
            outcome = self.right_outcome
            if not isinstance(outcome, CancellationOutcome) or outcome.status is not RightStatus.EXERCISED:
                raise ForwardValidationError("Cancelling under a right needs the right fully exercised")
            if outcome.notice.effective_at != self.effective_at:
                raise ForwardValidationError("The cancellation takes effect when the notice says")
        elif self.right_outcome is not None:
            raise ForwardValidationError(f"A {self.basis.value} cancellation is not under a right")


@dataclass(frozen=True, slots=True)
class CancellationResult:
    cancellation: ForwardCancellation
    event: object
    cancelled: tuple
    unaffected: tuple


def cancel_forward(cancellation: ForwardCancellation, deliveries=()) -> CancellationResult:
    if not isinstance(cancellation, ForwardCancellation):
        raise ForwardValidationError("Supply a forward cancellation")
    cancelled, unaffected = [], []
    for delivery in deliveries:
        if delivery.obligation.window.start >= cancellation.effective_at:
            cancelled.append(cancel(delivery, at=cancellation.effective_at, reason=cancellation.reason))
        else:
            unaffected.append(delivery)
    key = cancellation.instrument_id
    payload = {"cancellation_id": cancellation.cancellation_id, "basis": cancellation.basis.value,
               "reason": cancellation.reason}
    if cancellation.right_outcome is not None:
        payload["right_id"] = cancellation.right_outcome.right.right_id
    event = forward_event(ForwardEventType.CANCELLATION, event_id=f"{key}:cancellation:{cancellation.cancellation_id}",
                          instrument_id=key, effective_at=cancellation.effective_at,
                          recorded_at=cancellation.recorded_at, payload=payload)
    return CancellationResult(cancellation, event, tuple(cancelled), tuple(unaffected))
