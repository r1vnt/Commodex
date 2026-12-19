"""Validation for correlation and covariance payoffs (Section 17)."""

from __future__ import annotations

from dataclasses import dataclass

from .basket_correlation import BasketCorrelationPayoff
from .correlation_swap import CorrelationSwapPayoff
from .covariance_swap import CovarianceSwapPayoff
from .pairwise import PairwiseCorrelationPayoff

__all__ = (
    "CorrelationValidationIssue",
    "CorrelationValidationReport",
    "validate_correlation_payoff",
)


@dataclass(frozen=True, slots=True)
class CorrelationValidationIssue:
    code: str
    message: str
    severity: str = "ERROR"


@dataclass(frozen=True, slots=True)
class CorrelationValidationReport:
    payoff_id: str
    issues: tuple[CorrelationValidationIssue, ...]

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "ERROR" for i in self.issues)


def validate_correlation_payoff(
    payoff: PairwiseCorrelationPayoff | BasketCorrelationPayoff | CorrelationSwapPayoff | CovarianceSwapPayoff,
    *,
    raise_on_error: bool = False,
) -> CorrelationValidationReport:
    if not isinstance(
        payoff,
        (PairwiseCorrelationPayoff, BasketCorrelationPayoff, CorrelationSwapPayoff, CovarianceSwapPayoff),
    ):
        raise TypeError("Unsupported correlation/covariance payoff type")
    issues: list[CorrelationValidationIssue] = []
    refs = payoff.get_underlying_references()
    if len(refs) < 2:
        issues.append(
            CorrelationValidationIssue(
                "IDENTICAL_SERIES",
                "Correlation/covariance payoff references fewer than 2 distinct underlying series",
                severity="WARNING",
            )
        )
    report = CorrelationValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        msgs = "; ".join(f"[{i.code}] {i.message}" for i in issues if i.severity == "ERROR")
        raise ValueError(f"Correlation payoff {payoff.payoff_id!r} failed validation: {msgs}")
    return report
