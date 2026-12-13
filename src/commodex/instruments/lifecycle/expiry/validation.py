"""Validation of expiry, maturity, and prompt-date records."""

from __future__ import annotations

from dataclasses import dataclass

from .expiration_outcomes import get_post_expiry_obligations
from .types import ExpirationOutcomeType, ExpiryRecord

__all__ = (
    "ExpiryValidationIssue",
    "ExpiryValidationResult",
    "validate_expiry_record",
)


@dataclass(frozen=True, slots=True)
class ExpiryValidationIssue:
    """Single validation diagnostic on an :class:`ExpiryRecord`."""

    code: str
    message: str


@dataclass(frozen=True, slots=True)
class ExpiryValidationResult:
    """Structured validation outcome for an :class:`ExpiryRecord`."""

    instrument_id: str
    issues: tuple[ExpiryValidationIssue, ...] = ()

    @property
    def is_valid(self) -> bool:
        return not self.issues

    def raise_if_invalid(self) -> None:
        if self.issues:
            summary = "; ".join(f"[{i.code}] {i.message}" for i in self.issues)
            raise ValueError(f"Expiry validation failed: {summary}")


def validate_expiry_record(record: ExpiryRecord) -> ExpiryValidationResult:
    """Validate structural invariants, ensuring expired != completed when obligations remain."""
    if not isinstance(record, ExpiryRecord):
        raise TypeError("record must be an ExpiryRecord")
    issues: list[ExpiryValidationIssue] = []

    if record.expiry_at is None and record.maturity_at is None and record.prompt_date is None:
        issues.append(
            ExpiryValidationIssue(
                code="LC_EXP_NO_DATES",
                message="ExpiryRecord must define at least one of expiry_at, maturity_at, or prompt_date",
            )
        )

    open_obs = get_post_expiry_obligations(record, include_discharged=False)
    if record.is_completed and open_obs:
        issues.append(
            ExpiryValidationIssue(
                code="LC_EXP_COMPLETED_WITH_OBLIGATIONS",
                message=f"Instrument cannot be marked completed while {len(open_obs)} post-expiry obligation(s) remain open",
            )
        )

    if record.outcome_type is ExpirationOutcomeType.PARTIAL_CONTINUATION and not record.surviving_leg_ids:
        issues.append(
            ExpiryValidationIssue(
                code="LC_EXP_MISSING_SURVIVING_LEGS",
                message="PARTIAL_CONTINUATION outcome requires surviving_leg_ids",
            )
        )

    if record.outcome_type is ExpirationOutcomeType.SETTLEMENT_ELECTION and not record.elected_settlement_method:
        issues.append(
            ExpiryValidationIssue(
                code="LC_EXP_MISSING_ELECTION",
                message="SETTLEMENT_ELECTION outcome requires elected_settlement_method",
            )
        )

    return ExpiryValidationResult(instrument_id=str(record.instrument_id), issues=tuple(issues))
