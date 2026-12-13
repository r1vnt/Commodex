"""Physical delivery settlement lifecycle tracking (Section 14.3)."""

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
    SettlementQuantityReference,
    SettlementRecordId,
    SettlementResult,
    SettlementState,
)

__all__ = ("record_physical_settlement",)


def record_physical_settlement(
    state: SettlementState,
    *,
    record_id: SettlementRecordId | str,
    dates: SettlementDateSchedule,
    source_id: str,
    physical_obligations: Iterable[PhysicalObligation] = (),
    associated_cash_obligations: Iterable[CashObligation] = (),
    settlement_result: SettlementResult | None = None,
    quantity_reference: SettlementQuantityReference | None = None,
    evidence_reference: str | None = None,
) -> SettlementActionResult:
    """Record physical delivery settlement obligations and any accompanying invoice cash obligations."""
    if not isinstance(state, SettlementState):
        raise TypeError("state must be a SettlementState")
    if not isinstance(dates, SettlementDateSchedule):
        raise TypeError("dates must be a SettlementDateSchedule")
    rid = SettlementRecordId(record_id)
    if state.get_record(rid) is not None:
        raise ValueError(f"Duplicate settlement record_id {str(rid)!r}")

    phys = tuple(physical_obligations)
    for ob in phys:
        if not isinstance(ob, PhysicalObligation):
            raise TypeError("physical_obligations must contain PhysicalObligation instances")
    cash = tuple(associated_cash_obligations)
    for ob in cash:
        if not isinstance(ob, CashObligation):
            raise TypeError("associated_cash_obligations must contain CashObligation instances")

    record = SettlementLifecycleRecord(
        record_id=rid,
        instrument_id=state.instrument_id,
        event_kind=SettlementLifecycleEventKind.PHYSICAL_DELIVERY_SETTLEMENT,
        method=SettlementMethod.PHYSICAL,
        status=SettlementLifecycleStatus.CALCULATED,
        dates=dates,
        obligations=(*phys, *cash),
        settlement_result=settlement_result,
        quantity_reference=quantity_reference or state.latest_quantity,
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
        dates.physical_settlement_date
        or dates.settlement_due_date
        or dates.settlement_calculation_date
        or dates.final_settlement_date
    )
    if occurred is None:
        raise ValueError(
            "SettlementDateSchedule must specify at least one date for physical settlement"
        )

    obs = ObservedEvent(
        event_id=f"EVT:PHYS_SETT:{rid}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.PHYSICAL_SETTLEMENT,
        status=LifecycleEventStatus.OCCURRED,
        occurred_at=occurred,
        source_id=record.source_id,
        evidence_reference=evidence_reference,
        payload={
            "settlement_event_kind": SettlementLifecycleEventKind.PHYSICAL_DELIVERY_SETTLEMENT.value,
            "record_id": str(rid),
            "obligation_ids": tuple(item.obligation_id for item in record.obligations),
            "physical_obligation_count": len(record.physical_obligations),
            "cash_obligation_count": len(record.cash_obligations),
        },
    )
    return SettlementActionResult(state=new_state, event=obs.to_lifecycle_event(), record=record)
