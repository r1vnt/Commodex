"""Validation suite for averaging and Asian payoff structures (Section 9)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..base import PayoffCapability
from .base import AveragingMethod, BaseAveragingPayoff
from .multiple_windows import MultipleWindowsAveragingPayoff

__all__ = (
    "AveragingValidationIssue",
    "AveragingValidationReport",
    "validate_averaging_payoff",
)


@dataclass(frozen=True, slots=True)
class AveragingValidationIssue:
    """Single validation finding on an averaging/Asian payoff."""

    code: str
    message: str


@dataclass(frozen=True, slots=True)
class AveragingValidationReport:
    """Immutable validation summary for a :class:`BaseAveragingPayoff`."""

    is_valid: bool
    payoff_id: str
    issues: tuple[AveragingValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid


def validate_averaging_payoff(
    payoff: BaseAveragingPayoff,
    *,
    raise_on_error: bool = False,
) -> AveragingValidationReport:
    """Validate averaging domain compatibility, capabilities, and window structure."""
    if not isinstance(payoff, BaseAveragingPayoff):
        raise TypeError(f"Expected BaseAveragingPayoff (got {type(payoff).__name__})")

    issues: list[AveragingValidationIssue] = []

    try:
        payoff.validate()
    except Exception as exc:
        issues.append(AveragingValidationIssue(code="BASE_VALIDATION_ERROR", message=str(exc)))

    if PayoffCapability.PATH_DEPENDENT not in payoff.declared_capabilities():
        issues.append(
            AveragingValidationIssue(
                code="MISSING_PATH_DEPENDENT_CAPABILITY",
                message="Averaging payoff must declare PayoffCapability.PATH_DEPENDENT",
            )
        )

    if payoff.averaging_method in (AveragingMethod.GEOMETRIC, AveragingMethod.HARMONIC) and payoff.allow_negative_prices:
        issues.append(
            AveragingValidationIssue(
                code="INCOMPATIBLE_NEGATIVE_PRICE_DOMAIN",
                message=(
                    f"averaging_method={payoff.averaging_method.value!r} requires strictly positive prices; "
                    "set allow_negative_prices=False"
                ),
            )
        )

    if payoff.averaging_method is AveragingMethod.TRIMMED and payoff.trim_fraction == Decimal("0"):
        trim_rule = getattr(payoff, "trim_rule", None)
        if trim_rule is None:
            issues.append(
                AveragingValidationIssue(
                    code="MISSING_TRIM_SPECIFICATION",
                    message="averaging_method='trimmed' requires an explicit trim_fraction > 0 or trim_rule",
                )
            )

    if isinstance(payoff, MultipleWindowsAveragingPayoff) and payoff.normalise_by_weight_sum:
        total_w = sum((w.weight for w in payoff.windows), Decimal("0"))
        if total_w == Decimal("0"):
            issues.append(
                AveragingValidationIssue(
                    code="ZERO_WINDOW_WEIGHT_SUM",
                    message="MultipleWindowsAveragingPayoff total window weight cannot be zero when normalising",
                )
            )

    report = AveragingValidationReport(
        is_valid=(len(issues) == 0),
        payoff_id=payoff.payoff_id,
        issues=tuple(issues),
    )
    if raise_on_error and not report.is_valid:
        raise ValueError(f"Averaging payoff {payoff.payoff_id!r} validation failed: {report.issues[0].message}")
    return report
