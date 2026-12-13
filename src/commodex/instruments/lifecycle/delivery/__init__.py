"""Public API for Commodex physical delivery lifecycle (Section 10)."""

from .acceptance import accept_delivery
from .base import DeliveryActionResult, DeliveryProgress, compute_delivery_progress
from .completion import complete_delivery
from .continuous_delivery import (
    ContinuousFlowSummary,
    calculate_scheduled_flow_quantity,
    record_continuous_flow,
)
from .delivery_end import end_delivery
from .delivery_schedule import (
    DeliverySchedulePlan,
    ScheduledTranche,
    create_delivery_schedule_plan,
)
from .delivery_start import commence_delivery
from .delivery_tranches import create_tranche_event, record_tranche_delivery
from .delivery_windows import (
    DeliveryWindowSpec,
    get_delivery_window,
    is_within_delivery_window,
)
from .discrete_delivery import (
    CARGO_MILESTONES,
    record_cargo_milestone,
    record_discrete_delivery,
)
from .documentary_events import record_documentary_event
from .entitlement_transfer import EntitlementTransferKind, record_entitlement_transfer
from .first_delivery import confirm_first_delivery, schedule_first_delivery
from .inspection import AssayRecord, InspectionRecord, record_assay, record_inspection
from .last_delivery import confirm_last_delivery, schedule_last_delivery
from .partial_delivery import correct_delivery_record, record_partial_delivery
from .quality_confirmation import QualityConfirmationResult, confirm_delivered_quality
from .quantity_confirmation import QuantityConfirmationResult, confirm_delivered_quantity
from .reconciliation import DeliveryReconciliationResult, reconcile_delivery
from .rejection import reject_delivery
from .risk_transfer import record_risk_transfer
from .title_transfer import record_title_transfer
from .types import (
    DeliveryId,
    DeliveryLifecycleStatus,
    DeliveryMilestoneType,
    DeliveryMode,
    DeliveryObligationState,
    DeliveryRecord,
    TrancheId,
    convert_delivery_quantity,
)
from .validation import (
    DeliveryValidationIssue,
    DeliveryValidationResult,
    validate_delivery_state,
)

__all__ = (
    # Core types & progress
    "DeliveryId",
    "TrancheId",
    "DeliveryMode",
    "DeliveryLifecycleStatus",
    "DeliveryMilestoneType",
    "DeliveryRecord",
    "DeliveryObligationState",
    "DeliveryActionResult",
    "DeliveryProgress",
    "convert_delivery_quantity",
    "compute_delivery_progress",
    # Milestones, windows, schedules, tranches
    "schedule_first_delivery",
    "confirm_first_delivery",
    "schedule_last_delivery",
    "confirm_last_delivery",
    "DeliveryWindowSpec",
    "get_delivery_window",
    "is_within_delivery_window",
    "commence_delivery",
    "end_delivery",
    "ScheduledTranche",
    "DeliverySchedulePlan",
    "create_delivery_schedule_plan",
    "create_tranche_event",
    "record_tranche_delivery",
    # Continuous, discrete, partial, entitlement delivery
    "ContinuousFlowSummary",
    "calculate_scheduled_flow_quantity",
    "record_continuous_flow",
    "CARGO_MILESTONES",
    "record_cargo_milestone",
    "record_discrete_delivery",
    "record_partial_delivery",
    "correct_delivery_record",
    "EntitlementTransferKind",
    "record_entitlement_transfer",
    # Inspection, assay, quantity/quality confirmation, acceptance, rejection
    "InspectionRecord",
    "AssayRecord",
    "record_inspection",
    "record_assay",
    "QuantityConfirmationResult",
    "confirm_delivered_quantity",
    "QualityConfirmationResult",
    "confirm_delivered_quality",
    "accept_delivery",
    "reject_delivery",
    # Title, risk, documents, reconciliation, completion, validation
    "record_title_transfer",
    "record_risk_transfer",
    "record_documentary_event",
    "DeliveryReconciliationResult",
    "reconcile_delivery",
    "complete_delivery",
    "DeliveryValidationIssue",
    "DeliveryValidationResult",
    "validate_delivery_state",
)
