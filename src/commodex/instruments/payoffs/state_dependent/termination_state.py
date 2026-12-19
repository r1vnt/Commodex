"""Early-termination mathematical state (autocallable, barrier knock-out, target redemption) (Section 31.2)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from ...specifications.identifiers import _text
from ..types import _req_utc

__all__ = (
    "TerminationReason",
    "TerminationState",
    "trigger_termination",
)


class TerminationReason(StrEnum):
    NONE = "none"
    AUTOCALL = "autocall"
    BARRIER_KNOCK_OUT = "barrier_knock_out"
    TARGET_REACHED = "target_reached"
    CALLER_EXERCISE = "caller_exercise"
    PUTTER_EXERCISE = "putter_exercise"
    CONTRACTUAL_CANCELLATION = "contractual_cancellation"


@dataclass(frozen=True, slots=True, kw_only=True)
class TerminationState:
    """Immutable termination status tracked inside payoff state evaluation."""

    terminated: bool = False
    reason: TerminationReason = TerminationReason.NONE
    terminated_at: datetime | None = None
    lifecycle_event_id: str | None = None

    def __post_init__(self) -> None:
        r = self.reason if isinstance(self.reason, TerminationReason) else TerminationReason(str(self.reason))
        object.__setattr__(self, "reason", r)
        if self.terminated and r is TerminationReason.NONE:
            raise ValueError("Terminated state must specify a non-NONE TerminationReason")
        if self.terminated_at is not None:
            object.__setattr__(self, "terminated_at", _req_utc(self.terminated_at, "terminated_at"))
        if self.lifecycle_event_id is not None:
            object.__setattr__(self, "lifecycle_event_id", _text(self.lifecycle_event_id, "lifecycle_event_id"))


def trigger_termination(
    state: TerminationState,
    *,
    reason: TerminationReason,
    terminated_at: datetime,
    lifecycle_event_id: str | None = None,
) -> TerminationState:
    """Idempotent pure transition marking early termination (preserves original reason if already terminated)."""
    if state.terminated:
        return state
    return TerminationState(
        terminated=True,
        reason=reason,
        terminated_at=terminated_at,
        lifecycle_event_id=lifecycle_event_id,
    )
