"""Cross-rule validation for collateral conventions."""

from __future__ import annotations

from .enums import CollateralArrangementType, CollateralAssetClass
from .types import CollateralConvention

__all__ = [
    "CollateralValidationError",
    "ensure_valid_collateral_convention",
    "validate_collateral_convention",
]


class CollateralValidationError(ValueError):
    """Raised when a :class:`CollateralConvention` fails consistency checks."""

    def __init__(self, issues: tuple[str, ...]) -> None:
        self.issues = issues
        super().__init__("; ".join(issues))


def validate_collateral_convention(convention: CollateralConvention) -> tuple[str, ...]:
    """Validate cross-component consistency of a :class:`CollateralConvention`."""
    if not isinstance(convention, CollateralConvention):
        raise TypeError("convention must be a CollateralConvention")

    issues: list[str] = []

    mc = convention.margin_currency
    if mc is not None:
        if mc.base_currency not in mc.eligible_currencies:
            issues.append(
                f"margin_currency.base_currency ({mc.base_currency}) is not in eligible_currencies"
            )
        for thresh in convention.thresholds:
            if not mc.is_eligible_currency(thresh.currency):
                issues.append(
                    f"threshold currency {thresh.currency} is not in margin_currency.eligible_currencies"
                )
        if convention.minimum_transfer is not None and not mc.is_eligible_currency(
            convention.minimum_transfer.currency
        ):
            issues.append(
                f"minimum_transfer currency {convention.minimum_transfer.currency} is not in eligible_currencies"
            )

    elig = convention.eligibility
    if elig is not None:
        if convention.haircuts is not None:
            for rule in convention.haircuts.rules:
                if not elig.is_asset_class_eligible(rule.asset_class):
                    issues.append(
                        f"haircut rule for {rule.asset_class.value} has no matching eligible asset"
                    )
        if convention.substitution is not None and convention.substitution.substitution_permitted:
            for repl in convention.substitution.permitted_replacement_classes:
                if not elig.is_asset_class_eligible(repl):
                    issues.append(
                        f"substitution replacement asset {repl.value} is not an eligible collateral class"
                    )
        if convention.remuneration is not None and convention.remuneration.remuneration_enabled:
            for rem_rule in convention.remuneration.rules:
                if not elig.is_asset_class_eligible(
                    CollateralAssetClass.CASH, currency=rem_rule.currency
                ):
                    issues.append(
                        f"remuneration currency {rem_rule.currency} is not eligible for cash collateral"
                    )

    if (
        convention.arrangement_type is CollateralArrangementType.EXCHANGE_CLEARED
        and not convention.margin_frequencies
    ):
        issues.append("EXCHANGE_CLEARED collateral convention requires at least one margin_frequency")

    return tuple(issues)


def ensure_valid_collateral_convention(convention: CollateralConvention) -> CollateralConvention:
    """Validate ``convention`` and raise :class:`CollateralValidationError` on issues."""
    issues = validate_collateral_convention(convention)
    if issues:
        raise CollateralValidationError(issues)
    return convention
