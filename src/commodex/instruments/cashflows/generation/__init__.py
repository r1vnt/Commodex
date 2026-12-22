"""Central incremental and idempotent cashflow generation engine integrating all upstream Commodex sources."""

from __future__ import annotations

from .context import CashFlowContext
from .engine import CashFlowGenerationEngine
from .enums import (
    CashFlowGenerationSource,
    DiagnosticSeverity,
    IncrementalChangeKind,
    NonMonetaryOutcomeKind,
    RevisionHandlingMode,
)
from .from_delivery import delivery_metadata, generate_from_deliveries
from .from_formulas import generate_from_formulas
from .from_lifecycle import generate_from_lifecycle_events
from .from_obligations import (
    SettlementObligationHandler,
    generate_from_settlement_obligations,
    match_payment_evidence,
)
from .from_payoffs import generate_from_exercises, generate_from_payoffs
from .from_schedules import generate_from_schedules
from .incremental import (
    are_economically_equivalent,
    reconcile_incremental_generation,
    stable_cashflow_id,
)
from .inputs import (
    ContractualFormulaInput,
    DeliveryObligationInput,
    ExerciseOutcomeInput,
    ExternalPaymentInput,
    LifecycleEventInput,
    PayoffOutcomeInput,
    RevisedObservationInput,
    ScheduledPaymentInput,
)
from .protocols import CashFlowGenerator, SourceCashFlowHandler
from .sources import GenerationScope, SourceOutput
from .result import (
    CashFlowGenerationResult,
    GenerationDiagnostic,
    IncrementalDiffEntry,
    IncrementalGenerationDiff,
    NonMonetaryOutcome,
    RequiredLifecycleEvent,
    RequiredObservation,
    SettlementEvidenceRecord,
    UnresolvedScheduleEntry,
)

__all__ = (
    # enums
    "CashFlowGenerationSource",
    "IncrementalChangeKind",
    "RevisionHandlingMode",
    "DiagnosticSeverity",
    "NonMonetaryOutcomeKind",
    # inputs & context
    "PayoffOutcomeInput",
    "LifecycleEventInput",
    "ScheduledPaymentInput",
    "DeliveryObligationInput",
    "ExerciseOutcomeInput",
    "ContractualFormulaInput",
    "ExternalPaymentInput",
    "RevisedObservationInput",
    "CashFlowContext",
    # protocols & engine
    "CashFlowGenerator",
    "SourceCashFlowHandler",
    "CashFlowGenerationEngine",
    # per-source generators
    "GenerationScope",
    "SourceOutput",
    "generate_from_payoffs",
    "generate_from_exercises",
    "generate_from_lifecycle_events",
    "generate_from_schedules",
    "generate_from_deliveries",
    "delivery_metadata",
    "generate_from_formulas",
    "generate_from_settlement_obligations",
    "SettlementObligationHandler",
    "match_payment_evidence",
    # incremental reconciliation
    "stable_cashflow_id",
    "are_economically_equivalent",
    "reconcile_incremental_generation",
    # result types
    "RequiredObservation",
    "RequiredLifecycleEvent",
    "UnresolvedScheduleEntry",
    "NonMonetaryOutcome",
    "SettlementEvidenceRecord",
    "GenerationDiagnostic",
    "IncrementalDiffEntry",
    "IncrementalGenerationDiff",
    "CashFlowGenerationResult",
)
