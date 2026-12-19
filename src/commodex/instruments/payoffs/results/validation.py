"""Validation utilities for structured multi-component ``PayoffResult`` objects (Section 33)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..enums import EvaluationStatus
from .base import PayoffResult
from .conditional import ConditionalResultComponent

__all__ = (
    "ResultValidationIssue",
    "ResultValidationReport",
    "validate_payoff_result",
)


@dataclass(frozen=True, slots=True)
class ResultValidationIssue:
    code: str
    message: str
    severity: str = "ERROR"


@dataclass(frozen=True, slots=True)
class ResultValidationReport:
    payoff_id: str
    issues: tuple[ResultValidationIssue, ...] = ()

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "ERROR" for i in self.issues)


def validate_payoff_result(result: Any) -> ResultValidationReport:
    """Validate Section 33.4 invariants: status/requirements consistency, unique IDs, and component integrity."""
    if not isinstance(result, PayoffResult):
        return ResultValidationReport(
            payoff_id="<invalid>",
            issues=(
                ResultValidationIssue(
                    code="NOT_A_PAYOFF_RESULT",
                    message=f"Expected results.PayoffResult, got {type(result).__name__}",
                ),
            ),
        )

    issues: list[ResultValidationIssue] = []
    seen_ids: set[str] = set()
    for c in result.components:
        if c.component_id in seen_ids:
            issues.append(
                ResultValidationIssue(
                    code="DUPLICATE_COMPONENT_ID",
                    message=f"Duplicate component_id {c.component_id!r}",
                )
            )
        seen_ids.add(c.component_id)
        if isinstance(c, ConditionalResultComponent) and not c.is_resolved and result.is_complete:
            issues.append(
                ResultValidationIssue(
                    code="UNRESOLVED_CONDITIONAL_IN_COMPLETE_RESULT",
                    message=f"Complete result contains unresolved conditional component {c.component_id!r}",
                )
            )

    if result.evaluation_status in (EvaluationStatus.UNRESOLVED, EvaluationStatus.PARTIAL):
        if not result.outstanding_requirements:
            issues.append(
                ResultValidationIssue(
                    code="MISSING_OUTSTANDING_REQUIREMENTS",
                    message=f"Result with status={result.evaluation_status.value!r} should list outstanding_requirements",
                    severity="WARNING",
                )
            )

    if result.evaluation_status is EvaluationStatus.COMPLETE and result.outstanding_requirements:
        issues.append(
            ResultValidationIssue(
                code="OUTSTANDING_REQUIREMENTS_IN_COMPLETE_RESULT",
                message="COMPLETE PayoffResult must not carry unresolved outstanding_requirements",
            )
        )

    return ResultValidationReport(payoff_id=result.payoff_reference.payoff_id, issues=tuple(issues))
