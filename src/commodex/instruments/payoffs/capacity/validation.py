"""Validation for capacity payoffs (Section 22.1)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import BaseCapacityPayoff, CapacityRateTimeBasis
from .reservation_fee import ReservationFeePayoff

__all__ = (
    "CapacityValidationIssue",
    "CapacityValidationReport",
    "validate_capacity_payoff",
)


@dataclass(frozen=True, slots=True)
class CapacityValidationIssue:
    code: str
    message: str
    severity: str = "ERROR"


@dataclass(frozen=True, slots=True)
class CapacityValidationReport:
    payoff_id: str
    issues: tuple[CapacityValidationIssue, ...]

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "ERROR" for i in self.issues)


def validate_capacity_payoff(
    payoff: BaseCapacityPayoff,
    *,
    raise_on_error: bool = False,
) -> CapacityValidationReport:
    if not isinstance(payoff, BaseCapacityPayoff):
        raise TypeError("payoff must be a BaseCapacityPayoff")
    issues: list[CapacityValidationIssue] = []
    if isinstance(payoff, ReservationFeePayoff):
        if payoff.rate_spec.time_basis is CapacityRateTimeBasis.PER_ENERGY_UNIT:
            issues.append(
                CapacityValidationIssue(
                    "INVALID_RESERVATION_TIME_BASIS",
                    "ReservationFeePayoff cannot use PER_ENERGY_UNIT rate basis",
                )
            )
    report = CapacityValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        msgs = "; ".join(f"[{i.code}] {i.message}" for i in issues if i.severity == "ERROR")
        raise ValueError(f"Capacity payoff {payoff.payoff_id!r} failed validation: {msgs}")
    return report
