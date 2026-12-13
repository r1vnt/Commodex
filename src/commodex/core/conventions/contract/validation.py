"""Cross-rule validation for contract conventions."""

from __future__ import annotations

from .enums import (
    ExerciseMethod,
    ExerciseOutcomeType,
    ExerciseStyle,
    ExpiryRuleType,
    ExtensionType,
)
from .types import ContractConvention

__all__ = [
    "ContractValidationError",
    "ensure_valid_contract_convention",
    "validate_contract_convention",
]


class ContractValidationError(ValueError):
    """Raised when a :class:`ContractConvention` has inconsistent contractual rules."""

    def __init__(self, issues: tuple[str, ...]) -> None:
        self.issues = issues
        super().__init__("; ".join(issues))


def validate_contract_convention(convention: ContractConvention) -> tuple[str, ...]:
    """Validate cross-field consistency of a :class:`ContractConvention`."""
    if not isinstance(convention, ContractConvention):
        raise TypeError("convention must be a ContractConvention")

    issues: list[str] = []

    # 1. Exercise style & outcome pairing
    if convention.exercise_style is not None and convention.exercise_outcome is None:
        issues.append("exercise_style is defined without an exercise_outcome")
    if convention.exercise_outcome is not None and convention.exercise_style is None:
        issues.append("exercise_outcome is defined without an exercise_style")

    if convention.exercise_style is not None:
        ex = convention.exercise_style
        if (
            ex.style is ExerciseStyle.BERMUDAN
            and not ex.exercise_dates
            and ex.exercise_schedule_reference is None
        ):
            issues.append(
                "BERMUDAN exercise_style requires exercise_dates or exercise_schedule_reference"
            )
        if (
            ex.method is ExerciseMethod.CONDITIONAL
            and ex.condition_reference is None
            and ex.automatic_exercise_threshold is None
        ):
            issues.append(
                "CONDITIONAL exercise method requires condition_reference or automatic_exercise_threshold"
            )

    if convention.exercise_outcome is not None:
        out = convention.exercise_outcome
        if (
            out.outcome_type
            in (
                ExerciseOutcomeType.FUTURES_POSITION,
                ExerciseOutcomeType.FORWARD_POSITION,
                ExerciseOutcomeType.SWAP_POSITION,
            )
            and out.underlying_contract_reference is None
        ):
            issues.append(
                f"{out.outcome_type.value} exercise outcome requires underlying_contract_reference"
            )

    # 2. Lifecycle vs top-level conflict checks
    if convention.lifecycle is not None:
        lc = convention.lifecycle
        if (
            convention.expiry_style is not None
            and lc.expiry is not None
            and convention.expiry_style != lc.expiry
        ):
            issues.append("Conflicting expiry_style on ContractConvention and lifecycle.expiry")
        if (
            convention.notice_terms is not None
            and lc.notice_terms is not None
            and convention.notice_terms != lc.notice_terms
        ):
            issues.append(
                "Conflicting notice_terms on ContractConvention and lifecycle.notice_terms"
            )
        if (
            convention.termination is not None
            and lc.termination is not None
            and convention.termination != lc.termination
        ):
            issues.append(
                "Conflicting termination on ContractConvention and lifecycle.termination"
            )
        if (
            convention.extension is not None
            and lc.extension is not None
            and convention.extension != lc.extension
        ):
            issues.append("Conflicting extension on ContractConvention and lifecycle.extension")

    # 3. Expiry rule completeness
    expiry = convention.effective_expiry
    if expiry is not None:
        if (
            expiry.rule_type
            in (
                ExpiryRuleType.RELATIVE_TO_DELIVERY_MONTH,
                ExpiryRuleType.RELATIVE_TO_DELIVERY_START,
                ExpiryRuleType.BUSINESS_DAY_OFFSET,
            )
            and expiry.anchor_reference is None
            and expiry.expiry_rule_reference is None
        ):
            issues.append(
                f"{expiry.rule_type.value} expiry requires anchor_reference or expiry_rule_reference"
            )

    # 4. Extension consistency
    ext = convention.effective_extension
    if ext is not None and ext.extension_type is not ExtensionType.NONE:
        if ext.extension_tenor is None:
            issues.append(
                f"extension_type={ext.extension_type.value} requires extension_tenor"
            )

    # 5. Optionality consistency (take-or-pay and make-up rights)
    opt = convention.optionality
    if opt is not None:
        if opt.take_or_pay is not None and opt.take_or_pay.make_up_enabled:
            if opt.make_up_rights is None or not opt.make_up_rights.enabled:
                issues.append(
                    "take_or_pay.make_up_enabled=True requires an enabled make_up_rights rule"
                )
        if (
            opt.make_up_rights is not None
            and opt.make_up_rights.enabled
            and opt.take_or_pay is not None
            and not opt.take_or_pay.make_up_enabled
        ):
            issues.append(
                "enabled make_up_rights conflicts with take_or_pay.make_up_enabled=False"
            )

    return tuple(issues)


def ensure_valid_contract_convention(convention: ContractConvention) -> ContractConvention:
    """Validate ``convention`` and raise :class:`ContractValidationError` on issues."""
    issues = validate_contract_convention(convention)
    if issues:
        raise ContractValidationError(issues)
    return convention
