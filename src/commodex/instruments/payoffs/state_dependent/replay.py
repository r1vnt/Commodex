"""Deterministic step-by-step replay of state transitions ``s_{t+1}=g(s_t,x_t,a_t), c_t=f(s_t,x_t,a_t)`` (Section 31.2)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from .state import PayoffStateRecord
from .transitions import StateTransitionProtocol, StepInput, StepTransitionOutcome

__all__ = (
    "StateReplayResult",
    "replay_state_transitions",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class StateReplayResult:
    """Complete audit trail of deterministic state-transition replay."""

    initial_state: PayoffStateRecord
    final_state: PayoffStateRecord
    steps: tuple[StepTransitionOutcome, ...]
    total_payoff: Decimal
    terminated_early: bool
    is_realised: bool


def replay_state_transitions(
    model: StateTransitionProtocol,
    initial_state: PayoffStateRecord,
    step_inputs: Sequence[StepInput],
    *,
    stop_on_termination: bool = True,
) -> StateReplayResult:
    """Replay ``step_inputs`` deterministically through ``model`` without mutating any state."""
    current = initial_state
    outcomes: list[StepTransitionOutcome] = []
    total = Decimal("0")
    terminated_early = False

    for idx, inp in enumerate(step_inputs):
        out = model.step(current, inp)
        outcomes.append(out)
        total += out.step_payoff
        current = out.state_after
        if out.terminated:
            if idx < len(step_inputs) - 1:
                terminated_early = True
            if stop_on_termination:
                break

    return StateReplayResult(
        initial_state=initial_state,
        final_state=current,
        steps=tuple(outcomes),
        total_payoff=total,
        terminated_early=terminated_early,
        is_realised=current.is_realised,
    )
