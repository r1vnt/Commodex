"""Validation suite for digital, binary, touch, and parametric payoffs (Section 10)."""

from __future__ import annotations

from dataclasses import dataclass

from ..base import PayoffCapability
from .asset_or_nothing import AssetOrNothingPayoff
from .base import AssetDeliveryMode, BaseDigitalPayoff, DigitalSettlementTiming
from .double_no_touch import DoubleNoTouchPayoff
from .double_touch import DoubleTouchPayoff
from .range_digital import RangeDigitalPayoff

__all__ = (
    "DigitalValidationIssue",
    "DigitalValidationReport",
    "validate_digital_payoff",
)


@dataclass(frozen=True, slots=True)
class DigitalValidationIssue:
    """Single validation finding on a digital payoff."""

    code: str
    message: str


@dataclass(frozen=True, slots=True)
class DigitalValidationReport:
    """Immutable validation summary for a :class:`BaseDigitalPayoff`."""

    is_valid: bool
    payoff_id: str
    issues: tuple[DigitalValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid


def validate_digital_payoff(
    payoff: BaseDigitalPayoff,
    *,
    raise_on_error: bool = False,
) -> DigitalValidationReport:
    """Validate structural, barrier, settlement timing, delivery, and capability invariants on ``payoff``."""
    if not isinstance(payoff, BaseDigitalPayoff):
        raise TypeError(f"Expected BaseDigitalPayoff (got {type(payoff).__name__})")

    issues: list[DigitalValidationIssue] = []

    try:
        payoff.validate()
    except Exception as exc:
        issues.append(DigitalValidationIssue(code="BASE_VALIDATION_ERROR", message=str(exc)))

    caps = payoff.declared_capabilities()
    if PayoffCapability.NON_LINEAR not in caps or PayoffCapability.CONDITIONAL not in caps:
        issues.append(
            DigitalValidationIssue(
                code="MISSING_DIGITAL_CAPABILITIES",
                message="Digital payoff must declare NON_LINEAR and CONDITIONAL capabilities",
            )
        )

    if payoff.settlement_timing is DigitalSettlementTiming.CONTINGENT and payoff.contingent_confirmation_key is None:
        issues.append(
            DigitalValidationIssue(
                code="MISSING_CONTINGENT_CONFIRMATION_KEY",
                message="CONTINGENT settlement requires contingent_confirmation_key",
            )
        )

    if isinstance(payoff, AssetOrNothingPayoff) and payoff.delivery_mode in (
        AssetDeliveryMode.PHYSICAL_DELIVERY,
        AssetDeliveryMode.ENTITLEMENT_DELIVERY,
    ):
        if payoff.asset_reference is None:
            issues.append(
                DigitalValidationIssue(
                    code="MISSING_ASSET_REFERENCE",
                    message="Physical or entitlement asset-or-nothing digital requires asset_reference",
                )
            )

    if isinstance(payoff, RangeDigitalPayoff) and payoff.upper_bound < payoff.lower_bound:
        issues.append(DigitalValidationIssue(code="INVALID_RANGE", message="upper_bound < lower_bound"))

    if isinstance(payoff, (DoubleTouchPayoff, DoubleNoTouchPayoff)) and payoff.upper_barrier <= payoff.lower_barrier:
        issues.append(DigitalValidationIssue(code="INVALID_BARRIER_PAIR", message="upper_barrier <= lower_barrier"))

    report = DigitalValidationReport(
        is_valid=(len(issues) == 0),
        payoff_id=payoff.payoff_id,
        issues=tuple(issues),
    )
    if raise_on_error and not report.is_valid:
        raise ValueError(f"Digital payoff {payoff.payoff_id!r} validation failed: {report.issues[0].message}")
    return report
