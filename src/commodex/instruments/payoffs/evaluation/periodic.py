"""Periodic / multi-period payoff evaluation backend (Section 34.1 & 34.3)."""

from __future__ import annotations

from typing import Any

from .base import core_result_to_structured
from .context_resolution import resolve_evaluation_context
from .types import EvaluationBackendKind, EvaluationOptions, EvaluationOutcome

__all__ = ("evaluate_periodic",)


def evaluate_periodic(
    payoff: Any,
    context: Any = None,
    *,
    options: EvaluationOptions | None = None,
) -> EvaluationOutcome:
    """Evaluate a periodic or multi-period commodity payoff preserving per-period component results (Section 34.3)."""
    rc = resolve_evaluation_context(context)
    pid = str(getattr(payoff, "payoff_id", type(payoff).__name__))
    core = payoff.evaluate(rc.raw_context)
    structured = core_result_to_structured(
        payoff,
        core,
        evaluation_mode=rc.evaluation_mode,
        state_before=rc.state_before,
        context_fingerprint=rc.context_fingerprint,
        preserve_component_children=bool(core.component_results),
    )
    return EvaluationOutcome(
        payoff_id=pid,
        backend=EvaluationBackendKind.PERIODIC,
        result=structured,
        core_result=core,
    )
