"""Settlement obligation reconciliation and discharge summary (Section 14)."""

from __future__ import annotations

from dataclasses import dataclass

from ...specifications.identifiers import InstrumentId
from .types import (
    CashObligation,
    PhysicalObligation,
    SettlementLifecycleEventKind,
    SettlementLifecycleStatus,
    SettlementState,
)

__all__ = (
    "SettlementReconciliationReport",
    "reconcile_settlement_state",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementReconciliationReport:
    """Audit summary of discharged, provisional, failed, and outstanding settlement obligations."""

    instrument_id: InstrumentId
    total_records: int
    confirmed_records: int
    provisional_records: int
    failed_records: int
    reversed_records: int
    outstanding_cash_obligations: tuple[CashObligation, ...]
    outstanding_physical_obligations: tuple[PhysicalObligation, ...]
    is_fully_discharged: bool
    discrepancies: tuple[str, ...]


def reconcile_settlement_state(state: SettlementState) -> SettlementReconciliationReport:
    """Reconcile all settlement records and highlight undischarged, provisional, or failed items."""
    if not isinstance(state, SettlementState):
        raise TypeError("state must be a SettlementState")

    confirmed = sum(
        1
        for r in state.records
        if r.status in {SettlementLifecycleStatus.CONFIRMED, SettlementLifecycleStatus.COMPLETED}
    )
    provisional = sum(1 for r in state.records if r.is_provisional)
    failed = sum(1 for r in state.records if r.status is SettlementLifecycleStatus.FAILED)
    reversed_cnt = sum(1 for r in state.records if r.status is SettlementLifecycleStatus.REVERSED)

    outstanding = state.outstanding_obligations()
    out_cash = tuple(o for o in outstanding if isinstance(o, CashObligation))
    out_phys = tuple(o for o in outstanding if isinstance(o, PhysicalObligation))

    discrepancies: list[str] = []
    if failed > 0:
        discrepancies.append(f"{failed} failed settlement record(s) require resolution")
    if out_cash:
        discrepancies.append(f"{len(out_cash)} cash obligation(s) remain undischarged")
    if out_phys:
        discrepancies.append(f"{len(out_phys)} physical obligation(s) remain undischarged")

    # Flag any provisional settlement lacking a corresponding true-up record
    true_up_targets = {
        r.related_record_id
        for r in state.records
        if r.event_kind is SettlementLifecycleEventKind.TRUE_UP_SETTLEMENT
        and r.related_record_id is not None
    }
    for r in state.active_records():
        if r.is_provisional and r.record_id not in true_up_targets:
            discrepancies.append(
                f"Provisional settlement {str(r.record_id)!r} has no true-up settlement recorded"
            )

    fully_discharged = (
        len(state.active_records()) > 0
        and len(discrepancies) == 0
        and state.status in {SettlementLifecycleStatus.CONFIRMED, SettlementLifecycleStatus.COMPLETED}
    )

    return SettlementReconciliationReport(
        instrument_id=state.instrument_id,
        total_records=len(state.records),
        confirmed_records=confirmed,
        provisional_records=provisional,
        failed_records=failed,
        reversed_records=reversed_cnt,
        outstanding_cash_obligations=out_cash,
        outstanding_physical_obligations=out_phys,
        is_fully_discharged=fully_discharged,
        discrepancies=tuple(discrepancies),
    )
