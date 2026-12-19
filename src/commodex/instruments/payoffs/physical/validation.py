"""Validation for physical commodity payoffs (Section 18)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import BasePhysicalPayoff
from .penalties import PhysicalPenaltyPayoff
from .true_up import TrueUpPhysicalPayoff

__all__ = (
    "PhysicalValidationIssue",
    "PhysicalValidationReport",
    "validate_physical_payoff",
)


@dataclass(frozen=True, slots=True)
class PhysicalValidationIssue:
    code: str
    message: str
    severity: str = "ERROR"


@dataclass(frozen=True, slots=True)
class PhysicalValidationReport:
    payoff_id: str
    issues: tuple[PhysicalValidationIssue, ...]

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "ERROR" for i in self.issues)


def validate_physical_payoff(
    payoff: BasePhysicalPayoff | TrueUpPhysicalPayoff | PhysicalPenaltyPayoff,
    *,
    raise_on_error: bool = False,
) -> PhysicalValidationReport:
    if not isinstance(payoff, (BasePhysicalPayoff, TrueUpPhysicalPayoff, PhysicalPenaltyPayoff)):
        raise TypeError("Unsupported physical payoff type")
    issues: list[PhysicalValidationIssue] = []
    if isinstance(payoff, BasePhysicalPayoff):
        if payoff.quantity is None and payoff.quantity_key is None and not hasattr(payoff, "underlying_physical"):
            issues.append(
                PhysicalValidationIssue(
                    "MISSING_QUANTITY_SPEC",
                    f"Physical payoff {payoff.payoff_id!r} declares neither quantity nor quantity_key",
                )
            )
    report = PhysicalValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        msgs = "; ".join(f"[{i.code}] {i.message}" for i in issues if i.severity == "ERROR")
        raise ValueError(f"Physical payoff {payoff.payoff_id!r} failed validation: {msgs}")
    return report
