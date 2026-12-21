"""External payment event records, six-strategy partial settlement allocation, and twelve-way reconciliation."""

from __future__ import annotations

from .allocation import (
    AllocationResult,
    ExplicitAllocationInstruction,
    ObligationSettlementPosition,
    PaymentExcessCredit,
    SettlementAllocationEntry,
    SettlementObligation,
    allocate_settlement_payments,
)
from .enums import (
    AllocationStrategy,
    PaymentEventKind,
    ReconciliationClassification,
)
from .events import (
    RecognisedAdjustment,
    SettlementPaymentEvent,
)
from .reconciliation import (
    ReconciliationRecord,
    ReconciliationReport,
    ReconciliationTolerance,
    reconcile_settlements,
)

__all__ = (
    # enums
    "PaymentEventKind",
    "AllocationStrategy",
    "ReconciliationClassification",
    # events
    "SettlementPaymentEvent",
    "RecognisedAdjustment",
    # allocation
    "SettlementObligation",
    "ExplicitAllocationInstruction",
    "SettlementAllocationEntry",
    "ObligationSettlementPosition",
    "PaymentExcessCredit",
    "AllocationResult",
    "allocate_settlement_payments",
    # reconciliation
    "ReconciliationTolerance",
    "ReconciliationRecord",
    "ReconciliationReport",
    "reconcile_settlements",
)
