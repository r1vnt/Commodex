"""Validation for commodity exchange payoffs (Section 14.3)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import ExchangeApplication, ExchangePayoff, ExchangeSettlementMode

__all__ = (
    "ExchangeValidationIssue",
    "ExchangeValidationReport",
    "validate_exchange_payoff",
)


@dataclass(frozen=True, slots=True)
class ExchangeValidationIssue:
    code: str
    message: str
    severity: str = "ERROR"


@dataclass(frozen=True, slots=True)
class ExchangeValidationReport:
    payoff_id: str
    issues: tuple[ExchangeValidationIssue, ...]

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "ERROR" for i in self.issues)


def validate_exchange_payoff(
    payoff: ExchangePayoff,
    *,
    raise_on_error: bool = False,
) -> ExchangeValidationReport:
    """Validate structural invariants of an exchange payoff (distinct legs, units for physical exchanges)."""
    if not isinstance(payoff, ExchangePayoff):
        raise TypeError("payoff must be an ExchangePayoff instance")

    issues: list[ExchangeValidationIssue] = []
    if (
        payoff.receive_leg.asset_reference == payoff.deliver_leg.asset_reference
        and payoff.receive_leg.location_reference == payoff.deliver_leg.location_reference
        and payoff.receive_leg.grade_reference == payoff.deliver_leg.grade_reference
    ):
        issues.append(
            ExchangeValidationIssue(
                "IDENTICAL_EXCHANGE_LEGS",
                "receive_leg and deliver_leg refer to the exact same asset, grade, and location",
                severity="WARNING",
            )
        )

    if payoff.settlement_mode is ExchangeSettlementMode.PHYSICAL_EXCHANGE:
        if payoff.receive_leg.unit is None or payoff.deliver_leg.unit is None:
            issues.append(
                ExchangeValidationIssue(
                    "MISSING_PHYSICAL_UNIT",
                    "PHYSICAL_EXCHANGE legs must declare explicit physical quantity units",
                )
            )

    if payoff.application is ExchangeApplication.LOCATION_EXCHANGE:
        if payoff.receive_leg.location_reference is None or payoff.deliver_leg.location_reference is None:
            issues.append(
                ExchangeValidationIssue(
                    "MISSING_LOCATION_REFERENCE",
                    "LOCATION_EXCHANGE legs should declare location_reference on both legs",
                )
            )

    if payoff.application is ExchangeApplication.GRADE_EXCHANGE:
        if payoff.receive_leg.grade_reference is None or payoff.deliver_leg.grade_reference is None:
            issues.append(
                ExchangeValidationIssue(
                    "MISSING_GRADE_REFERENCE",
                    "GRADE_EXCHANGE legs should declare grade_reference on both legs",
                )
            )

    report = ExchangeValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        msgs = "; ".join(f"[{i.code}] {i.message}" for i in issues if i.severity == "ERROR")
        raise ValueError(f"Exchange payoff {payoff.payoff_id!r} failed validation: {msgs}")
    return report
