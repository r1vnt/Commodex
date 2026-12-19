"""Terminal payoff evaluation backend (Section 34.1 & 34.3)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from .scalar import evaluate_scalar
from .types import EvaluationBackendKind, EvaluationOptions, EvaluationOutcome

__all__ = ("evaluate_terminal",)


def evaluate_terminal(
    payoff: Any,
    context: Any = None,
    *,
    options: EvaluationOptions | None = None,
) -> EvaluationOutcome:
    """Evaluate a terminal maturity/expiry payoff (Section 34.3)."""
    out = evaluate_scalar(payoff, context, options=options)
    return replace(out, backend=EvaluationBackendKind.TERMINAL)
