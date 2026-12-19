"""Validation utilities for payoff settlement outcomes (Section 32)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .conditional import ConditionalSettlementOutcome
from .hybrid import HybridSettlementOutcome
from .provisional import ProvisionalSettlementOutcome
from .residual import ResidualSettlementOutcome
from .types import BaseSettlementOutcome

__all__ = (
    "SettlementValidationIssue",
    "SettlementValidationReport",
    "validate_settlement_outcome",
)


@dataclass(frozen=True, slots=True)
class SettlementValidationIssue:
    code: str
    message: str
    severity: str = "ERROR"


@dataclass(frozen=True, slots=True)
class SettlementValidationReport:
    outcome_id: str
    issues: tuple[SettlementValidationIssue, ...] = ()

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "ERROR" for i in self.issues)


def validate_settlement_outcome(outcome: Any) -> SettlementValidationReport:
    """Validate structural integrity of any :class:`BaseSettlementOutcome` recursively."""
    if not isinstance(outcome, BaseSettlementOutcome):
        return SettlementValidationReport(
            outcome_id="<invalid>",
            issues=(
                SettlementValidationIssue(
                    code="NOT_A_SETTLEMENT_OUTCOME",
                    message=f"Expected BaseSettlementOutcome, got {type(outcome).__name__}",
                ),
            ),
        )

    issues: list[SettlementValidationIssue] = []
    if isinstance(outcome, HybridSettlementOutcome):
        seen_ids: set[str] = set()
        for child in outcome.outcomes:
            if child.outcome_id in seen_ids:
                issues.append(
                    SettlementValidationIssue(
                        code="DUPLICATE_HYBRID_OUTCOME_ID",
                        message=f"Duplicate child outcome_id {child.outcome_id!r}",
                    )
                )
            seen_ids.add(child.outcome_id)
            issues.extend(validate_settlement_outcome(child).issues)

    if isinstance(outcome, ConditionalSettlementOutcome) and not outcome.is_resolved:
        issues.append(
            SettlementValidationIssue(
                code="UNRESOLVED_CONDITIONAL_OUTCOME",
                message=f"Conditional outcome {outcome.outcome_id!r} has no selected_outcome yet",
                severity="WARNING",
            )
        )

    if isinstance(outcome, ProvisionalSettlementOutcome):
        issues.extend(validate_settlement_outcome(outcome.provisional_outcome).issues)

    if isinstance(outcome, ResidualSettlementOutcome):
        issues.extend(validate_settlement_outcome(outcome.residual_outcome).issues)

    return SettlementValidationReport(outcome_id=outcome.outcome_id, issues=tuple(issues))
