"""Entitlement observables package (Section 26).

Provides immutable, externally supplied registry observations for transferable
commodity and environmental entitlements (warehouse warrants, agricultural receipts,
carbon allowances, renewable certificates, and capacity entitlements).
"""

from __future__ import annotations

from .balance import (
    EntitlementBalanceObservation,
    EntitlementBalanceReconciliation,
    create_entitlement_balance,
    reconcile_entitlement_balance,
)
from .cancellation import (
    EntitlementCancellationObservation,
    create_entitlement_cancellation,
)
from .certificate import CertificateObservation, create_certificate_observation
from .eligibility import (
    EntitlementEligibilityObservation,
    create_eligibility_observation,
)
from .issuance import EntitlementIssuanceObservation, create_entitlement_issuance
from .ownership import EntitlementOwnershipObservation, create_ownership_observation
from .redemption import EntitlementRedemptionObservation, create_entitlement_redemption
from .registry_status import (
    TERMINAL_REGISTRY_STATUSES,
    TRANSFERABLE_REGISTRY_STATUSES,
    RegistryStatusObservation,
    create_registry_status_observation,
    is_transferable_status,
)
from .retirement import EntitlementRetirementObservation, create_entitlement_retirement
from .surrender import EntitlementSurrenderObservation, create_entitlement_surrender
from .transfer import EntitlementTransferObservation, create_entitlement_transfer
from .types import (
    CancellationReason,
    EligibilityOutcome,
    EncumbranceKind,
    EntitlementKind,
    EntitlementObservation,
    RegistryEntitlementStatus,
)
from .validation import (
    EntitlementValidationIssue,
    EntitlementValidationResult,
    validate_balance_consistency,
    validate_eligibility_on_date,
    validate_transfer_against_registry_status,
    validate_vintage_validity,
)
from .vintage import EntitlementVintageObservation, create_vintage_observation
from .warehouse_receipt import (
    WarehouseReceiptObservation,
    create_warehouse_receipt_observation,
)
from .warehouse_warrant import (
    WarehouseWarrantObservation,
    create_warehouse_warrant_observation,
)

__all__ = (
    # types
    "EntitlementKind",
    "RegistryEntitlementStatus",
    "EligibilityOutcome",
    "EncumbranceKind",
    "CancellationReason",
    "EntitlementObservation",
    # balances, ownership, status
    "EntitlementBalanceObservation",
    "EntitlementBalanceReconciliation",
    "create_entitlement_balance",
    "reconcile_entitlement_balance",
    "EntitlementOwnershipObservation",
    "create_ownership_observation",
    "TRANSFERABLE_REGISTRY_STATUSES",
    "TERMINAL_REGISTRY_STATUSES",
    "RegistryStatusObservation",
    "create_registry_status_observation",
    "is_transferable_status",
    # observed registry events
    "EntitlementIssuanceObservation",
    "create_entitlement_issuance",
    "EntitlementTransferObservation",
    "create_entitlement_transfer",
    "EntitlementRedemptionObservation",
    "create_entitlement_redemption",
    "EntitlementRetirementObservation",
    "create_entitlement_retirement",
    "EntitlementSurrenderObservation",
    "create_entitlement_surrender",
    "EntitlementCancellationObservation",
    "create_entitlement_cancellation",
    # eligibility, vintage, warrants, receipts, certificates
    "EntitlementEligibilityObservation",
    "create_eligibility_observation",
    "EntitlementVintageObservation",
    "create_vintage_observation",
    "WarehouseWarrantObservation",
    "create_warehouse_warrant_observation",
    "WarehouseReceiptObservation",
    "create_warehouse_receipt_observation",
    "CertificateObservation",
    "create_certificate_observation",
    # validation
    "EntitlementValidationIssue",
    "EntitlementValidationResult",
    "validate_balance_consistency",
    "validate_transfer_against_registry_status",
    "validate_eligibility_on_date",
    "validate_vintage_validity",
)
