"""Validation suite for all Commodex linear payoff structures (Section 7)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..base import PayoffCapability
from .accreting import AccretingLinearPayoff
from .amortising import AmortisingLinearPayoff
from .base import BaseLinearPayoff
from .futures import FuturesPayoff
from .multi_period import MultiPeriodLinearPayoff

__all__ = (
    "LinearValidationIssue",
    "LinearValidationReport",
    "validate_linear_payoff",
)


@dataclass(frozen=True, slots=True)
class LinearValidationIssue:
    """Single validation finding on a linear payoff definition."""

    code: str
    message: str


@dataclass(frozen=True, slots=True)
class LinearValidationReport:
    """Immutable validation summary for a :class:`BaseLinearPayoff`."""

    is_valid: bool
    payoff_id: str
    issues: tuple[LinearValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid


def validate_linear_payoff(
    payoff: BaseLinearPayoff,
    *,
    raise_on_error: bool = False,
) -> LinearValidationReport:
    """Validate structural, multiplier, currency, schedule, and double-discharge invariants on ``payoff``."""
    if not isinstance(payoff, BaseLinearPayoff):
        raise TypeError(f"Expected BaseLinearPayoff (got {type(payoff).__name__})")

    issues: list[LinearValidationIssue] = []

    try:
        payoff.validate()
    except Exception as exc:
        issues.append(LinearValidationIssue(code="BASE_VALIDATION_ERROR", message=str(exc)))

    if PayoffCapability.LINEAR not in payoff.declared_capabilities():
        issues.append(
            LinearValidationIssue(
                code="MISSING_LINEAR_CAPABILITY",
                message="Linear payoff must declare PayoffCapability.LINEAR",
            )
        )

    mult = getattr(payoff, "contract_multiplier", None)
    if mult is not None and mult <= Decimal("0"):
        issues.append(
            LinearValidationIssue(
                code="INVALID_MULTIPLIER",
                message=f"contract_multiplier must be strictly positive (got {mult})",
            )
        )

    if isinstance(payoff, FuturesPayoff) and payoff.prior_variation_settled:
        if payoff.prior_settlement_key is None and payoff.prior_settlement_price is None:
            issues.append(
                LinearValidationIssue(
                    code="FUTURES_DOUBLE_DISCHARGE_RISK",
                    message="Cleared futures payoff with prior_variation_settled=True must reference prior settlement",
                )
            )

    if isinstance(payoff, MultiPeriodLinearPayoff):
        for child in payoff.periods:
            child_report = validate_linear_payoff(child, raise_on_error=False)
            for ci in child_report.issues:
                issues.append(
                    LinearValidationIssue(
                        code=f"CHILD_{ci.code}",
                        message=f"{child.payoff_id}: {ci.message}",
                    )
                )

    if isinstance(payoff, (AmortisingLinearPayoff, AccretingLinearPayoff)):
        qtys = [p.quantity for p in payoff.periods]
        if any(q is None for q in qtys):
            issues.append(
                LinearValidationIssue(
                    code="SCHEDULE_MISSING_QUANTITY",
                    message="Amortising/Accreting schedules require explicit numeric quantities",
                )
            )

    report = LinearValidationReport(
        is_valid=(len(issues) == 0),
        payoff_id=payoff.payoff_id,
        issues=tuple(issues),
    )
    if raise_on_error and not report.is_valid:
        raise ValueError(f"Linear payoff {payoff.payoff_id!r} validation failed: {report.issues[0].message}")
    return report
