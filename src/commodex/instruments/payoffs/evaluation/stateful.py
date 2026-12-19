"""State-dependent payoff evaluation backend supporting both direct payoffs and transition models (Section 34.1 & 34.3)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from ..state_dependent.state import PayoffStateRecord
from ..state_dependent.transitions import StateTransitionProtocol, StepInput
from .base import core_result_to_structured
from .context_resolution import resolve_evaluation_context
from .replay import evaluate_replay
from .types import EvaluationBackendKind, EvaluationOptions, EvaluationOutcome

__all__ = ("evaluate_stateful",)


def evaluate_stateful(
    payoff: Any,
    context: Any = None,
    *,
    initial_state: PayoffStateRecord | None = None,
    step_inputs: Sequence[StepInput] | None = None,
    options: EvaluationOptions | None = None,
) -> EvaluationOutcome:
    """Evaluate a state-dependent payoff or replay a :class:`StateTransitionProtocol` (Section 34.3)."""
    if initial_state is not None and step_inputs is not None and hasattr(payoff, "step"):
        return evaluate_replay(payoff, initial_state, step_inputs, options=options)

    rc = resolve_evaluation_context(context)
    pid = str(getattr(payoff, "payoff_id", type(payoff).__name__))
    core = payoff.evaluate(rc.raw_context)
    structured = core_result_to_structured(
        payoff,
        core,
        evaluation_mode=rc.evaluation_mode,
        state_before=rc.state_before,
        context_fingerprint=rc.context_fingerprint,
    )
    return EvaluationOutcome(
        payoff_id=pid,
        backend=EvaluationBackendKind.STATEFUL,
        result=structured,
        core_result=core,
    )
