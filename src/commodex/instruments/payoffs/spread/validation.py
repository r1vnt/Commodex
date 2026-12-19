"""Validation suite for commodity spread payoffs (Section 13)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..base import PayoffCapability
from .base import BaseSpreadPayoff

__all__ = (
    "SpreadValidationIssue",
    "SpreadValidationReport",
    "validate_spread_payoff",
)


@dataclass(frozen=True, slots=True)
class SpreadValidationIssue:
    """Single validation finding on a spread payoff."""

    code: str
    message: str


@dataclass(frozen=True, slots=True)
class SpreadValidationReport:
    """Immutable validation summary for a :class:`BaseSpreadPayoff`."""

    is_valid: bool
    payoff_id: str
    issues: tuple[SpreadValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid


def validate_spread_payoff(
    payoff: BaseSpreadPayoff,
    *,
    raise_on_error: bool = False,
) -> SpreadValidationReport:
    """Validate leg uniqueness, non-zero coefficients, capabilities, and currency normalisation on ``payoff``."""
    if not isinstance(payoff, BaseSpreadPayoff):
        raise TypeError(f"Expected BaseSpreadPayoff (got {type(payoff).__name__})")

    issues: list[SpreadValidationIssue] = []

    try:
        payoff.validate()
    except Exception as exc:
        issues.append(SpreadValidationIssue(code="BASE_VALIDATION_ERROR", message=str(exc)))

    if PayoffCapability.MULTI_ASSET not in payoff.declared_capabilities():
        issues.append(
            SpreadValidationIssue(
                code="MISSING_MULTI_ASSET_CAPABILITY",
                message="Spread payoff must declare PayoffCapability.MULTI_ASSET",
            )
        )

    legs = payoff.get_legs()
    if len(legs) < 2:
        issues.append(SpreadValidationIssue(code="INSUFFICIENT_LEGS", message="Spread requires at least 2 legs"))

    if all(leg.coefficient == Decimal("0") for leg in legs):
        issues.append(SpreadValidationIssue(code="ALL_ZERO_COEFFICIENTS", message="All spread leg coefficients are zero"))

    seen_ids: set[str] = set()
    for leg in legs:
        if leg.leg_id in seen_ids:
            issues.append(SpreadValidationIssue(code="DUPLICATE_LEG_ID", message=f"Duplicate leg_id {leg.leg_id!r}"))
        seen_ids.add(leg.leg_id)

    report = SpreadValidationReport(
        is_valid=(len(issues) == 0),
        payoff_id=payoff.payoff_id,
        issues=tuple(issues),
    )
    if raise_on_error and not report.is_valid:
        raise ValueError(f"Spread payoff {payoff.payoff_id!r} validation failed: {report.issues[0].message}")
    return report
