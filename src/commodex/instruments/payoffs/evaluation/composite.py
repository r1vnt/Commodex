"""Composite multi-leg payoff evaluation backend preserving distinct leg components (Section 34.1 & 34.3)."""

from __future__ import annotations

from typing import Any

from .base import core_result_to_structured
from .context_resolution import resolve_evaluation_context
from .types import EvaluationBackendKind, EvaluationOptions, EvaluationOutcome

__all__ = ("evaluate_composite",)


def evaluate_composite(
    payoff: Any,
    context: Any = None,
    *,
    preserve_leg_components: bool = True,
    options: EvaluationOptions | None = None,
) -> EvaluationOutcome:
    """Evaluate a multi-leg strategy or composite payoff preserving constituent legs separately (Section 34.3)."""
    rc = resolve_evaluation_context(context)
    pid = str(getattr(payoff, "payoff_id", type(payoff).__name__))
    core = payoff.evaluate(rc.raw_context)
    structured = core_result_to_structured(
        payoff,
        core,
        evaluation_mode=rc.evaluation_mode,
        state_before=rc.state_before,
        context_fingerprint=rc.context_fingerprint,
        preserve_component_children=preserve_leg_components and bool(core.component_results),
    )
    return EvaluationOutcome(
        payoff_id=pid,
        backend=EvaluationBackendKind.COMPOSITE,
        result=structured,
        core_result=core,
    )
