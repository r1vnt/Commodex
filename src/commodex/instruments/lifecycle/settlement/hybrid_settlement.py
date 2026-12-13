"""Hybrid settlement lifecycle tracking combining simultaneous cash and physical obligations (Section 14)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace

from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.types import ObservedEvent
from .types import (
    CashObligation,
    PhysicalObligation,
    SettlementActionResult,
    SettlementDateSchedule,
    SettlementLifecycleEventKind,
    SettlementLifecycleRecord,
    SettlementLifecycleStatus,
    SettlementMethod,
    SettlementRecordId,
    SettlementResult,
    SettlementState,
)

__all__ = ("record_hybrid_settlement",)


def record_hybrid_settlement(
    state: SettlementState,
    *,
    record_id: SettlementRecordId | str,
    dates: SettlementDateSchedule,
    cash_obligations: Iterable[CashObligation],
    physical_obligations: Iterable[PhysicalObligation],
    source_id: str,
    event_kind: SettlementLifecycleEventKind | str = SettlementLifecycleEventKind.PHYSICAL_DELIVERY_SETTLEMENT,
    settlement_result: SettlementResult | None = None,
    evidence_reference: str | None = None,
) -> SettlementActionResult:
    """Record a hybrid settlement tracking both monetary and physical obligations simultaneously."""
    if not isinstance(state, SettlementState):
        raise TypeError("state must be a SettlementState")
    if not isinstance(dates, SettlementDateSchedule):
        raise TypeError("dates must be a SettlementDateSchedule")
    rid = SettlementRecordId(record_id)
    if state.get_record(rid) is not None:
        raise ValueError(f"Duplicate settlement record_id {str(rid)!r}")

    cash = tuple(cash_obligations)
    phys = tuple(physical_obligations)
    if not cash or not phys:
        raise ValueError(
            "Hybrid settlement requires at least one CashObligation and at least one PhysicalObligation"
        )
    for ob in cash:
        if not isinstance(ob, CashObligation):
            raise TypeError("cash_obligations must contain CashObligation instances")
    for ob in phys:
        if not isinstance(ob, PhysicalObligation):
            raise TypeError("physical_obligations must contain PhysicalObligation instances")

    kind = SettlementLifecycleEventKind(event_kind)
    record = SettlementLifecycleRecord(
        record_id=rid,
        instrument_id=state.instrument_id,
        event_kind=kind,
        method=SettlementMethod.HYBRID,
        status=SettlementLifecycleStatus.CALCULATED,
        dates=dates,
        obligations=(*phys, *cash),
        settlement_result=settlement_result,
        source_id=source_id,
        evidence_reference=evidence_reference,
    )
    new_state = replace(
        state,
        status=SettlementLifecycleStatus.CALCULATED,
        dates=state.dates.merge_from(dates),
        records=(*state.records, record),
    )

    occurred = (
        dates.settlement_calculation_date
        or dates.physical_settlement_date
        or dates.cash_payment_date
        or dates.settlement_due_date
        or dates.final_settlement_date
    )
    if occurred is None:
        raise ValueError("SettlementDateSchedule must specify at least one date for hybrid settlement")

    obs = ObservedEvent(
        event_id=f"EVT:HYBRID_SETT:{rid}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.FINAL_SETTLEMENT,
        status=LifecycleEventStatus.OCCURRED,
        occurred_at=occurred,
        source_id=record.source_id,
        evidence_reference=evidence_reference,
        payload={
            "settlement_event_kind": kind.value,
            "record_id": str(rid),
            "method": SettlementMethod.HYBRID.value,
            "obligation_ids": tuple(item.obligation_id for item in record.obligations),
            "cash_obligation_count": len(cash),
            "physical_obligation_count": len(phys),
        },
    )
    return SettlementActionResult(state=new_state, event=obs.to_lifecycle_event(), record=record)
