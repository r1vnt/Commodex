"""Validation for transportation payoffs (Section 22.2)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import BaseTransportationPayoff

__all__ = (
    "TransportationValidationIssue",
    "TransportationValidationReport",
    "validate_transportation_payoff",
)


@dataclass(frozen=True, slots=True)
class TransportationValidationIssue:
    code: str
    message: str
    severity: str = "ERROR"


@dataclass(frozen=True, slots=True)
class TransportationValidationReport:
    payoff_id: str
    issues: tuple[TransportationValidationIssue, ...]

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "ERROR" for i in self.issues)


def validate_transportation_payoff(
    payoff: BaseTransportationPayoff,
    *,
    raise_on_error: bool = False,
) -> TransportationValidationReport:
    if not isinstance(payoff, BaseTransportationPayoff):
        raise TypeError("payoff must be a BaseTransportationPayoff")
    issues: list[TransportationValidationIssue] = []
    if (
        payoff.source_location is not None
        and payoff.sink_location is not None
        and payoff.source_location == payoff.sink_location
    ):
        issues.append(
            TransportationValidationIssue(
                "IDENTICAL_SOURCE_AND_SINK",
                f"source_location and sink_location are identical ({payoff.source_location!r})",
                severity="WARNING",
            )
        )
    report = TransportationValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        msgs = "; ".join(f"[{i.code}] {i.message}" for i in issues if i.severity == "ERROR")
        raise ValueError(f"Transportation payoff {payoff.payoff_id!r} failed validation: {msgs}")
    return report
