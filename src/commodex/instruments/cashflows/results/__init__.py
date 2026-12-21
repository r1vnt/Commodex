"""Structured result containers for cashflows, schedules, projections, settlements, reconciliation, and diagnostics."""

from __future__ import annotations

from .cashflow_result import CashFlowResult
from .cashflow_schedule import CashFlowSchedule
from .diagnostics import (
    CashFlowConflict,
    CashFlowDiagnostics,
    ConflictKind,
    DiagnosticMessage,
    DiagnosticSeverity,
    TraceStep,
)
from .projection_result import (
    ProjectedCashFlowItem,
    ProjectionResult,
    ProjectionSummaryResult,
    ScenarioProjectionResult,
    ScenarioProjectionSet,
)
from .reconciliation_result import (
    ReconciliationRecord,
    ReconciliationReport,
    ReconciliationResult,
)
from .settlement_result import (
    AllocationResult,
    ObligationSettlementPosition,
    PaymentExcessCredit,
    SettlementAllocationEntry,
    SettlementResult,
)

__all__ = (
    # diagnostics
    "DiagnosticSeverity",
    "ConflictKind",
    "DiagnosticMessage",
    "CashFlowConflict",
    "TraceStep",
    "CashFlowDiagnostics",
    # cashflow & schedule
    "CashFlowResult",
    "CashFlowSchedule",
    # projection
    "ProjectionResult",
    "ProjectedCashFlowItem",
    "ScenarioProjectionResult",
    "ScenarioProjectionSet",
    "ProjectionSummaryResult",
    # settlement
    "AllocationResult",
    "ObligationSettlementPosition",
    "PaymentExcessCredit",
    "SettlementAllocationEntry",
    "SettlementResult",
    # reconciliation
    "ReconciliationRecord",
    "ReconciliationReport",
    "ReconciliationResult",
)
