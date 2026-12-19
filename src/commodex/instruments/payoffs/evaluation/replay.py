"""Deterministic state-transition replay evaluation backend (Section 34.1 & 31.2)."""

from __future__ import annotations

from collections.abc import Sequence

from ..enums import EvaluationMode, EvaluationStatus
from ..results.base import PayoffResult as StructuredPayoffResult
from ..results.diagnostics import DiagnosticSeverity, PayoffDiagnostic
from ..results.monetary import MonetaryResultComponent
from ..results.scalar import ScalarResultComponent
from ..state_dependent.replay import replay_state_transitions
from ..state_dependent.state import PayoffStateRecord
from ..state_dependent.transitions import StateTransitionProtocol, StepInput
from ..types import PayoffReference
from .types import EvaluationBackendKind, EvaluationOptions, EvaluationOutcome

__all__ = ("evaluate_replay",)


def evaluate_replay(
    model: StateTransitionProtocol,
    initial_state: PayoffStateRecord,
    step_inputs: Sequence[StepInput],
    *,
    payoff_id: str | None = None,
    stop_on_termination: bool = True,
    options: EvaluationOptions | None = None,
) -> EvaluationOutcome:
    """Replay a :class:`StateTransitionProtocol` and wrap the outcome into a Section 33 structured result."""
    rep = replay_state_transitions(
        model,
        initial_state,
        step_inputs,
        stop_on_termination=stop_on_termination,
    )
    pid = payoff_id or f"replay:{type(model).__name__}"
    ccy = getattr(model, "currency", None)
    mode = EvaluationMode.REALISED if rep.is_realised else EvaluationMode.SIMULATED

    if isinstance(ccy, str) and len(ccy) == 3:
        comp = MonetaryResultComponent(component_id=f"{pid}:total", amount=rep.total_payoff, currency=ccy)
    else:
        comp = ScalarResultComponent(component_id=f"{pid}:total", value=rep.total_payoff)

    structured = StructuredPayoffResult(
        payoff_reference=PayoffReference(payoff_id=pid, payoff_type="state_replay", is_linear=False, currency=ccy),
        evaluation_status=EvaluationStatus.COMPLETE,
        evaluation_mode=mode,
        components=(comp,),
        state_before=rep.initial_state.state,
        state_after=rep.final_state.state,
        diagnostics=(
            PayoffDiagnostic(
                code="REPLAY_SUMMARY",
                message=f"steps={len(rep.steps)}, terminated_early={rep.terminated_early}",
                severity=DiagnosticSeverity.INFO,
            ),
        ),
    )
    return EvaluationOutcome(
        payoff_id=pid,
        backend=EvaluationBackendKind.STATEFUL,
        result=structured,
    )
