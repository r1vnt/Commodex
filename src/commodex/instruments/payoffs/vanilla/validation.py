"""Validation suite for vanilla commodity option payoffs (Section 8)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..base import PayoffCapability
from .base import BaseVanillaPayoff, VanillaSettlementMethod
from .capped_call import CappedCallPayoff
from .capped_put import CappedPutPayoff
from .leveraged import LeveragedVanillaPayoff
from .multi_exercise import MultiExercisePayoff
from .partial_exercise import PartialExercisePayoff

__all__ = (
    "VanillaValidationIssue",
    "VanillaValidationReport",
    "validate_vanilla_payoff",
)


@dataclass(frozen=True, slots=True)
class VanillaValidationIssue:
    """Single validation finding on a vanilla option payoff definition."""

    code: str
    message: str


@dataclass(frozen=True, slots=True)
class VanillaValidationReport:
    """Immutable validation summary for a :class:`BaseVanillaPayoff`."""

    is_valid: bool
    payoff_id: str
    issues: tuple[VanillaValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid


def validate_vanilla_payoff(
    payoff: BaseVanillaPayoff,
    *,
    raise_on_error: bool = False,
) -> VanillaValidationReport:
    """Validate structural, settlement, exercise, cap/floor, and multiplier invariants on ``payoff``."""
    if not isinstance(payoff, BaseVanillaPayoff):
        raise TypeError(f"Expected BaseVanillaPayoff (got {type(payoff).__name__})")

    issues: list[VanillaValidationIssue] = []

    try:
        payoff.validate()
    except Exception as exc:
        issues.append(VanillaValidationIssue(code="BASE_VALIDATION_ERROR", message=str(exc)))

    if PayoffCapability.NON_LINEAR not in payoff.declared_capabilities():
        issues.append(
            VanillaValidationIssue(
                code="MISSING_NON_LINEAR_CAPABILITY",
                message="Vanilla option payoff must declare PayoffCapability.NON_LINEAR",
            )
        )

    if payoff.settlement_method in (
        VanillaSettlementMethod.PHYSICAL,
        VanillaSettlementMethod.FUTURES,
        VanillaSettlementMethod.SWAP,
    ) and payoff.underlying_instrument_ref is None:
        issues.append(
            VanillaValidationIssue(
                code="MISSING_UNDERLYING_REFERENCE",
                message=f"settlement_method={payoff.settlement_method.value!r} requires underlying_instrument_ref",
            )
        )

    if isinstance(payoff, CappedCallPayoff):
        if payoff.cap_price is not None and payoff.strike_price is not None and payoff.cap_price < payoff.strike_price:
            issues.append(VanillaValidationIssue(code="INVALID_CAP", message="cap_price < strike_price"))

    if isinstance(payoff, CappedPutPayoff):
        if payoff.floor_price is not None and payoff.strike_price is not None and payoff.floor_price > payoff.strike_price:
            issues.append(VanillaValidationIssue(code="INVALID_FLOOR", message="floor_price > strike_price"))

    if isinstance(payoff, LeveragedVanillaPayoff) and payoff.leverage <= Decimal("0"):
        issues.append(VanillaValidationIssue(code="INVALID_LEVERAGE", message="leverage must be > 0"))

    if isinstance(payoff, PartialExercisePayoff) and payoff.min_exercise_quantity > payoff.total_quantity:
        issues.append(VanillaValidationIssue(code="INVALID_PARTIAL_MIN", message="min_exercise_quantity > total_quantity"))

    if isinstance(payoff, MultiExercisePayoff) and payoff.max_exercises > len(payoff.slots):
        issues.append(
            VanillaValidationIssue(
                code="MAX_EXERCISES_EXCEEDS_SLOTS",
                message=f"max_exercises ({payoff.max_exercises}) exceeds available exercise slots ({len(payoff.slots)})",
            )
        )

    report = VanillaValidationReport(
        is_valid=(len(issues) == 0),
        payoff_id=payoff.payoff_id,
        issues=tuple(issues),
    )
    if raise_on_error and not report.is_valid:
        raise ValueError(f"Vanilla payoff {payoff.payoff_id!r} validation failed: {report.issues[0].message}")
    return report
