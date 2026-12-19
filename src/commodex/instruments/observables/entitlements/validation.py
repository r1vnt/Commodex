"""Validation for entitlement observables, balances, registry status transferability, and eligibility (Section 26)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from .balance import EntitlementBalanceObservation
from .eligibility import EntitlementEligibilityObservation
from .registry_status import RegistryStatusObservation, is_transferable_status
from .transfer import EntitlementTransferObservation
from .vintage import EntitlementVintageObservation

__all__ = (
    "EntitlementValidationIssue",
    "EntitlementValidationResult",
    "validate_balance_consistency",
    "validate_transfer_against_registry_status",
    "validate_eligibility_on_date",
    "validate_vintage_validity",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class EntitlementValidationIssue:
    """Structured diagnostic emitted during entitlement observation validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class EntitlementValidationResult:
    """Immutable validation report for entitlement observables."""

    is_valid: bool
    issues: tuple[EntitlementValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "error")

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "warning")


def validate_balance_consistency(obs: EntitlementBalanceObservation) -> EntitlementValidationResult:
    """Verify ``available_quantity + encumbered_quantity == total_quantity`` when both are present."""
    if not isinstance(obs, EntitlementBalanceObservation):
        raise TypeError("obs must be an EntitlementBalanceObservation")
    issues: list[EntitlementValidationIssue] = []

    if obs.available_quantity is not None and obs.encumbered_quantity is not None:
        if obs.available_quantity + obs.encumbered_quantity != obs.total_quantity:
            issues.append(
                EntitlementValidationIssue(
                    code="BALANCE_SPLIT_MISMATCH",
                    message=(
                        f"available ({obs.available_quantity}) + encumbered ({obs.encumbered_quantity}) "
                        f"!= total ({obs.total_quantity})"
                    ),
                    field_path="total_quantity",
                )
            )

    return EntitlementValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_transfer_against_registry_status(
    transfer: EntitlementTransferObservation,
    status_obs: RegistryStatusObservation,
) -> EntitlementValidationResult:
    """Verify an entitlement's observed registry status prior to transfer is transferable."""
    if not isinstance(transfer, EntitlementTransferObservation) or not isinstance(status_obs, RegistryStatusObservation):
        raise TypeError("transfer must be EntitlementTransferObservation and status_obs must be RegistryStatusObservation")
    issues: list[EntitlementValidationIssue] = []

    if transfer.entitlement_reference != status_obs.entitlement_reference:
        issues.append(
            EntitlementValidationIssue(
                code="ENTITLEMENT_REFERENCE_MISMATCH",
                message=(
                    f"Transfer reference {transfer.entitlement_reference!r} != "
                    f"status reference {status_obs.entitlement_reference!r}"
                ),
                field_path="entitlement_reference",
            )
        )
    if not is_transferable_status(status_obs):
        issues.append(
            EntitlementValidationIssue(
                code="NON_TRANSFERABLE_REGISTRY_STATUS",
                message=(
                    f"Registry status {status_obs.registry_status.value!r} on "
                    f"{status_obs.entitlement_reference!r} does not permit transfer"
                ),
                field_path="registry_status",
            )
        )

    return EntitlementValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_eligibility_on_date(
    obs: EntitlementEligibilityObservation,
    *,
    as_of_date: date,
) -> EntitlementValidationResult:
    """Validate that an eligibility observation reports ELIGIBLE on ``as_of_date``."""
    if not isinstance(obs, EntitlementEligibilityObservation):
        raise TypeError("obs must be an EntitlementEligibilityObservation")
    issues: list[EntitlementValidationIssue] = []

    if not obs.is_eligible_on(as_of_date):
        issues.append(
            EntitlementValidationIssue(
                code="ENTITLEMENT_NOT_ELIGIBLE",
                message=(
                    f"Entitlement {obs.entitlement_reference!r} is not eligible for "
                    f"{obs.target_venue_or_scheme!r} on {as_of_date.isoformat()} (outcome={obs.outcome.value!r})"
                ),
                field_path="outcome",
            )
        )

    return EntitlementValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_vintage_validity(
    obs: EntitlementVintageObservation,
    *,
    as_of_date: date,
) -> EntitlementValidationResult:
    """Validate that a vintage observation is not expired as of ``as_of_date``."""
    if not isinstance(obs, EntitlementVintageObservation):
        raise TypeError("obs must be an EntitlementVintageObservation")
    issues: list[EntitlementValidationIssue] = []

    if obs.is_expired_on(as_of_date):
        issues.append(
            EntitlementValidationIssue(
                code="ENTITLEMENT_VINTAGE_EXPIRED",
                message=(
                    f"Entitlement {obs.entitlement_reference!r} (vintage {obs.vintage_year}) "
                    f"expired on {obs.expiry_date.isoformat() if obs.expiry_date else 'unknown'}"
                ),
                field_path="expiry_date",
            )
        )

    return EntitlementValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
