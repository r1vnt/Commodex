"""Validation for state-dependent payoffs and lifecycle-linked state records (Sections 16 & 31)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import BaseStateDependentPayoff
from .state import PayoffStateRecord
from .state_variables import StateVariableSchema

__all__ = (
    "StateDependentValidationIssue",
    "StateDependentValidationReport",
    "validate_state_dependent_payoff",
    "validate_state_record",
)


@dataclass(frozen=True, slots=True)
class StateDependentValidationIssue:
    code: str
    message: str
    severity: str = "ERROR"


@dataclass(frozen=True, slots=True)
class StateDependentValidationReport:
    payoff_id: str
    issues: tuple[StateDependentValidationIssue, ...]

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "ERROR" for i in self.issues)


def validate_state_dependent_payoff(
    payoff: BaseStateDependentPayoff,
    *,
    raise_on_error: bool = False,
) -> StateDependentValidationReport:
    if not isinstance(payoff, BaseStateDependentPayoff):
        raise TypeError("payoff must be a BaseStateDependentPayoff")
    issues: list[StateDependentValidationIssue] = []
    report = StateDependentValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        msgs = "; ".join(f"[{i.code}] {i.message}" for i in issues if i.severity == "ERROR")
        raise ValueError(f"State-dependent payoff {payoff.payoff_id!r} failed validation: {msgs}")
    return report


def validate_state_record(
    record: PayoffStateRecord,
    *,
    schema: StateVariableSchema | None = None,
    require_lifecycle_link_for_realised: bool = True,
) -> StateDependentValidationReport:
    """Validate Section 31.3 Lifecycle linkage and optional :class:`StateVariableSchema` bounds."""
    issues: list[StateDependentValidationIssue] = []
    if require_lifecycle_link_for_realised and record.is_realised:
        if record.lifecycle_snapshot_id is None and not record.lifecycle_event_ids:
            issues.append(
                StateDependentValidationIssue(
                    "MISSING_LIFECYCLE_LINK",
                    "Realised PayoffStateRecord should link to a lifecycle_snapshot_id or lifecycle_event_ids",
                )
            )
    if not record.is_realised and record.lifecycle_snapshot_id is not None:
        issues.append(
            StateDependentValidationIssue(
                "HYPOTHETICAL_CLAIMS_LIFECYCLE_SNAPSHOT",
                "Hypothetical PayoffStateRecord must not claim a realised lifecycle_snapshot_id",
            )
        )
    if schema is not None:
        for msg in schema.validate_values(record.state.values):
            issues.append(StateDependentValidationIssue("SCHEMA_VIOLATION", msg))
    return StateDependentValidationReport(payoff_id=record.state.state_id, issues=tuple(issues))
