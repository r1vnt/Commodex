"""Result objects for payment-to-obligation matching results and discrepancies."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from ..settlement.enums import ReconciliationClassification
from ..settlement.reconciliation import ReconciliationRecord, ReconciliationReport
from .diagnostics import (
    CashFlowConflict,
    CashFlowDiagnostics,
    ConflictKind,
    DiagnosticMessage,
    DiagnosticSeverity,
)

__all__ = (
    "ReconciliationRecord",
    "ReconciliationReport",
    "ReconciliationResult",
)


def _conflict_kind_for(classification: ReconciliationClassification) -> ConflictKind:
    return {
        ReconciliationClassification.DUPLICATE: ConflictKind.DUPLICATE_PAYMENT,
        ReconciliationClassification.CURRENCY_MISMATCH: ConflictKind.CURRENCY_CONFLICT,
        ReconciliationClassification.AMOUNT_MISMATCH: ConflictKind.AMOUNT_DISCREPANCY,
        ReconciliationClassification.OVERPAID: ConflictKind.AMOUNT_DISCREPANCY,
        ReconciliationClassification.UNDERPAID: ConflictKind.AMOUNT_DISCREPANCY,
        ReconciliationClassification.DATE_MISMATCH: ConflictKind.DATE_DISCREPANCY,
        ReconciliationClassification.COUNTERPARTY_MISMATCH: ConflictKind.COUNTERPARTY_DISCREPANCY,
    }.get(classification, ConflictKind.OTHER)


@dataclass(frozen=True, kw_only=True)
class ReconciliationResult:
    """High-level immutable reconciliation summary distinguishing clean matches from discrepancies."""

    as_of_date: date
    report: ReconciliationReport
    diagnostics: CashFlowDiagnostics = field(default_factory=CashFlowDiagnostics)

    @classmethod
    def from_report(
        cls,
        report: ReconciliationReport,
        *,
        diagnostics: CashFlowDiagnostics | None = None,
    ) -> ReconciliationResult:
        if not isinstance(report, ReconciliationReport):
            raise TypeError(f"Expected ReconciliationReport, got {type(report).__name__}")

        conflicts: list[CashFlowConflict] = []
        msgs: list[DiagnosticMessage] = []
        for idx, rec in enumerate(report.records):
            if rec.primary_classification is not ReconciliationClassification.FULLY_MATCHED:
                conflicts.append(
                    CashFlowConflict(
                        conflict_id=f"RECON-CONFLICT-{idx + 1}",
                        kind=_conflict_kind_for(rec.primary_classification),
                        description=(
                            f"Event {rec.event_id} ({rec.source_system}/{rec.external_transaction_id}): "
                            f"{rec.primary_classification.value}"
                        ),
                        cashflow_ids=(rec.matched_cashflow_id,) if rec.matched_cashflow_id else (),
                        obligation_ids=(rec.matched_obligation_id,) if rec.matched_obligation_id else (),
                    )
                )
                msgs.append(
                    DiagnosticMessage(
                        code=f"RECON_{rec.primary_classification.value.upper()}",
                        severity=DiagnosticSeverity.WARNING,
                        message=(
                            f"Reconciliation discrepancy on event {rec.event_id}: "
                            f"{', '.join(sorted(c.value for c in rec.classifications))}"
                        ),
                        cashflow_id=rec.matched_cashflow_id,
                        obligation_id=rec.matched_obligation_id,
                    )
                )

        auto_diag = CashFlowDiagnostics(messages=tuple(msgs), conflicts=tuple(conflicts))
        merged = CashFlowDiagnostics.merge((auto_diag, diagnostics)) if diagnostics is not None else auto_diag
        return cls(as_of_date=report.as_of_date, report=report, diagnostics=merged)

    @property
    def matched_records(self) -> tuple[ReconciliationRecord, ...]:
        return tuple(
            r for r in self.report.records if r.primary_classification is ReconciliationClassification.FULLY_MATCHED
        )

    @property
    def discrepancy_records(self) -> tuple[ReconciliationRecord, ...]:
        return tuple(
            r for r in self.report.records if r.primary_classification is not ReconciliationClassification.FULLY_MATCHED
        )

    @property
    def duplicate_records(self) -> tuple[ReconciliationRecord, ...]:
        return self.report.records_with(ReconciliationClassification.DUPLICATE)

    @property
    def unmatched_records(self) -> tuple[ReconciliationRecord, ...]:
        return self.report.records_with(ReconciliationClassification.UNMATCHED)

    @property
    def counts_by_classification(self) -> dict[ReconciliationClassification, int]:
        counts: dict[ReconciliationClassification, int] = {}
        for rec in self.report.records:
            for c in rec.classifications:
                counts[c] = counts.get(c, 0) + 1
        return counts

    @property
    def is_clean(self) -> bool:
        return len(self.discrepancy_records) == 0 and len(self.report.overdue_unpaid_obligations) == 0
