"""Immutable result, diagnostic, non-monetary outcome, and incremental diff types for cashflow generation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ..base import CashFlow
from ..identifiers import (
    CashFlowId,
    CurrencyCode,
    InstrumentId,
    ObligationId,
    PaymentId,
    SpecificationVersion,
)
from .context import CashFlowContext
from .enums import (
    CashFlowGenerationSource,
    DiagnosticSeverity,
    IncrementalChangeKind,
    NonMonetaryOutcomeKind,
)

__all__ = (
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


@dataclass(frozen=True, slots=True, kw_only=True)
class RequiredObservation:
    """Missing or future observation required to resolve an instrument cashflow."""

    observation_key: str
    source: CashFlowGenerationSource
    related_cashflow_id: CashFlowId | None = None
    related_obligation_id: ObligationId | None = None
    description: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class RequiredLifecycleEvent:
    """Lifecycle event (e.g. exercise confirmation, delivery confirmation) required to resolve an obligation."""

    event_type: str
    source: CashFlowGenerationSource
    related_cashflow_id: CashFlowId | None = None
    related_obligation_id: ObligationId | None = None
    description: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class UnresolvedScheduleEntry:
    """Payment schedule entry whose payment date or contractual amount cannot yet be determined."""

    schedule_key: str
    reason: str
    related_cashflow_id: CashFlowId | None = None
    missing_inputs: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class NonMonetaryOutcome:
    """Physical delivery, position establishment, registry entitlement, or non-cash outcome NOT converted to cash."""

    outcome_id: str
    kind: NonMonetaryOutcomeKind
    source: CashFlowGenerationSource
    description: str
    quantity: Decimal | None = None
    unit: str | None = None
    related_obligation_id: ObligationId | None = None
    related_cashflow_id: CashFlowId | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementEvidenceRecord:
    """Reconciled settlement evidence from an external payment record (strictly NOT a new economic obligation)."""

    payment_id: PaymentId
    amount: Decimal
    currency: CurrencyCode
    payment_date: date
    matched_cashflow_id: CashFlowId | None = None
    matched_obligation_id: ObligationId | None = None
    matched: bool = False
    creates_new_obligation: bool = False
    notes: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class GenerationDiagnostic:
    """Structured warning, info, or error message emitted during cashflow generation."""

    code: str
    severity: DiagnosticSeverity
    message: str
    source: CashFlowGenerationSource | None = None
    related_cashflow_id: CashFlowId | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class IncrementalDiffEntry:
    """Single obligation/cashflow classification entry in an incremental re-evaluation diff."""

    change_kind: IncrementalChangeKind
    cashflow: CashFlow
    prior_cashflow: CashFlow | None = None
    reason: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class IncrementalGenerationDiff:
    """Structured six-way incremental classification preventing blind regeneration/duplication."""

    new_obligations: tuple[CashFlow, ...] = ()
    resolved_existing: tuple[CashFlow, ...] = ()
    superseded_projections: tuple[CashFlow, ...] = ()
    adjustments: tuple[CashFlow, ...] = ()
    cancellations: tuple[CashFlow, ...] = ()
    unchanged: tuple[CashFlow, ...] = ()
    entries: tuple[IncrementalDiffEntry, ...] = ()

    @property
    def is_idempotent_noop(self) -> bool:
        """True when re-evaluation resulted in zero new, resolved, superseded, adjusted, or cancelled obligations."""
        return not (
            self.new_obligations
            or self.resolved_existing
            or self.superseded_projections
            or self.adjustments
            or self.cancellations
        )


@dataclass(frozen=True, kw_only=True)
class CashFlowGenerationResult:
    """Complete immutable output of :meth:`CashFlowGenerator.generate`."""

    instrument_id: InstrumentId
    instrument_version: str
    specification_version: SpecificationVersion | None
    context: CashFlowContext
    cashflows: tuple[CashFlow, ...] = ()
    unresolved_cashflows: tuple[CashFlow, ...] = ()
    unresolved_schedules: tuple[UnresolvedScheduleEntry, ...] = ()
    required_observations: tuple[RequiredObservation, ...] = ()
    required_lifecycle_events: tuple[RequiredLifecycleEvent, ...] = ()
    conditional_obligations: tuple[CashFlow, ...] = ()
    non_monetary_outcomes: tuple[NonMonetaryOutcome, ...] = ()
    settlement_evidence: tuple[SettlementEvidenceRecord, ...] = ()
    warnings: tuple[GenerationDiagnostic, ...] = ()
    diagnostics: tuple[GenerationDiagnostic, ...] = ()
    reconciliation_diff: IncrementalGenerationDiff = IncrementalGenerationDiff()

    @property
    def all_active_cashflows(self) -> tuple[CashFlow, ...]:
        """Deduplicated union of resolved, unresolved, and conditional cashflows."""
        by_id: dict[CashFlowId, CashFlow] = {}
        for group in (self.cashflows, self.unresolved_cashflows, self.conditional_obligations):
            for cf in group:
                by_id[cf.cashflow_id] = cf
        return tuple(by_id.values())
