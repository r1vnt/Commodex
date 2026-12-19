"""Validation for processing payoffs (Section 22.3)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import BaseProcessingPayoff
from .processing_margin import ProcessingMarginPayoff

__all__ = (
    "ProcessingValidationIssue",
    "ProcessingValidationReport",
    "validate_processing_payoff",
)


@dataclass(frozen=True, slots=True)
class ProcessingValidationIssue:
    code: str
    message: str
    severity: str = "ERROR"


@dataclass(frozen=True, slots=True)
class ProcessingValidationReport:
    payoff_id: str
    issues: tuple[ProcessingValidationIssue, ...]

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "ERROR" for i in self.issues)


def validate_processing_payoff(
    payoff: BaseProcessingPayoff,
    *,
    raise_on_error: bool = False,
) -> ProcessingValidationReport:
    if not isinstance(payoff, BaseProcessingPayoff):
        raise TypeError("payoff must be a BaseProcessingPayoff")
    issues: list[ProcessingValidationIssue] = []
    if isinstance(payoff, ProcessingMarginPayoff):
        in_ids = [s.stream_id for s in payoff.input_streams]
        out_ids = [s.stream_id for s in payoff.output_streams]
        if len(set(in_ids)) != len(in_ids):
            issues.append(ProcessingValidationIssue("DUPLICATE_INPUT_STREAM", "Duplicate stream_id in input_streams"))
        if len(set(out_ids)) != len(out_ids):
            issues.append(ProcessingValidationIssue("DUPLICATE_OUTPUT_STREAM", "Duplicate stream_id in output_streams"))
    report = ProcessingValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        msgs = "; ".join(f"[{i.code}] {i.message}" for i in issues if i.severity == "ERROR")
        raise ValueError(f"Processing payoff {payoff.payoff_id!r} failed validation: {msgs}")
    return report
