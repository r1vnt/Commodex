"""Evaluation context validation enforcing point-in-time and realised-vs-simulated guarantees (Section 34.3)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..context import PayoffContext, validate_payoff_context
from ..enums import EvaluationMode

__all__ = (
    "EvaluationValidationIssue",
    "EvaluationValidationReport",
    "validate_evaluation_context",
)


@dataclass(frozen=True, slots=True)
class EvaluationValidationIssue:
    code: str
    message: str
    severity: str = "ERROR"


@dataclass(frozen=True, slots=True)
class EvaluationValidationReport:
    is_valid: bool
    issues: tuple[EvaluationValidationIssue, ...] = ()


def validate_evaluation_context(
    context: Any,
    *,
    payoff: Any = None,
    require_payoff_context: bool = False,
) -> EvaluationValidationReport:
    """Validate an evaluation context prior to running a payoff calculation (Section 34.3)."""
    issues: list[EvaluationValidationIssue] = []

    if context is None:
        if require_payoff_context:
            issues.append(EvaluationValidationIssue("MISSING_CONTEXT", "Evaluation context cannot be None"))
        return EvaluationValidationReport(is_valid=not any(i.severity == "ERROR" for i in issues), issues=tuple(issues))

    if isinstance(context, PayoffContext):
        ctx_report = validate_payoff_context(context)
        for ci in ctx_report.issues:
            issues.append(
                EvaluationValidationIssue(
                    code=ci.code,
                    message=ci.message,
                    severity=ci.severity.upper(),
                )
            )
        if context.evaluation_mode is EvaluationMode.REALISED and context.hypothetical_observations:
            issues.append(
                EvaluationValidationIssue(
                    "HYPOTHETICAL_IN_REALISED_MODE",
                    "EvaluationMode.REALISED must not consume hypothetical_observations",
                )
            )
    elif not isinstance(context, Mapping):
        issues.append(
            EvaluationValidationIssue(
                "UNSUPPORTED_CONTEXT_TYPE",
                f"Expected PayoffContext or Mapping, got {type(context).__name__}",
            )
        )

    return EvaluationValidationReport(
        is_valid=not any(i.severity == "ERROR" for i in issues),
        issues=tuple(issues),
    )
