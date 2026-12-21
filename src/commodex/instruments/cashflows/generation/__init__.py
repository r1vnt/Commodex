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
