"""Settlement lifecycle package tracking all settlement dates, events, and obligations (Section 14)."""

from .adjustments import record_settlement_correction, record_settlement_reversal
from .cash_settlement import (
    record_cash_settlement,
    record_exercise_settlement,
    record_option_premium_settlement,
    record_periodic_swap_settlement,
)
from .daily_settlement import record_daily_settlement
from .failed_settlement import record_failed_settlement
from .final_settlement import record_final_settlement
from .hybrid_settlement import record_hybrid_settlement
from .physical_settlement import record_physical_settlement
from .provisional import record_provisional_settlement
from .reconciliation import SettlementReconciliationReport, reconcile_settlement_state
from .settlement_confirmation import confirm_settlement
from .settlement_due import mark_settlement_due, resolve_settlement_due_date
from .settlement_election import record_settlement_election
from .settlement_price import record_settlement_price
from .settlement_quantity import record_settlement_quantity
from .true_up import record_true_up_settlement
from .types import (
    CashObligation,
    PhysicalObligation,
    SettlementActionResult,
    SettlementAdjustment,
    SettlementDateSchedule,
    SettlementElection,
    SettlementElectionId,
    SettlementElectionRecord,
    SettlementEvent,
    SettlementLifecycleEventKind,
    SettlementLifecycleRecord,
    SettlementLifecycleStatus,
    SettlementMethod,
    SettlementObligation,
    SettlementPriceReference,
    SettlementQuantityReference,
    SettlementRecordId,
    SettlementResult,
    SettlementState,
)
from .validation import validate_settlement_state
from .variation_settlement import record_final_variation, record_intraday_variation

__all__ = (
    # Core settlement re-exports
    "SettlementMethod",
    "SettlementEvent",
    "SettlementObligation",
    "CashObligation",
    "PhysicalObligation",
    "SettlementResult",
    "SettlementAdjustment",
    "SettlementElection",
    # Types & enums
    "SettlementRecordId",
    "SettlementElectionId",
    "SettlementLifecycleEventKind",
    "SettlementLifecycleStatus",
    "SettlementDateSchedule",
    "SettlementPriceReference",
    "SettlementQuantityReference",
    "SettlementElectionRecord",
    "SettlementLifecycleRecord",
    "SettlementState",
    "SettlementActionResult",
    # Price, quantity, due date & election
    "record_settlement_price",
    "record_settlement_quantity",
    "resolve_settlement_due_date",
    "mark_settlement_due",
    "record_settlement_election",
    # Variation, final, cash, physical, hybrid
    "record_daily_settlement",
    "record_intraday_variation",
    "record_final_variation",
    "record_final_settlement",
    "record_cash_settlement",
    "record_periodic_swap_settlement",
    "record_option_premium_settlement",
    "record_exercise_settlement",
    "record_physical_settlement",
    "record_hybrid_settlement",
    # Provisional, corrections, reversals, true-up, failure, confirmation
    "record_provisional_settlement",
    "record_settlement_correction",
    "record_settlement_reversal",
    "record_true_up_settlement",
    "record_failed_settlement",
    "confirm_settlement",
    # Reconciliation & validation
    "SettlementReconciliationReport",
    "reconcile_settlement_state",
    "validate_settlement_state",
)
