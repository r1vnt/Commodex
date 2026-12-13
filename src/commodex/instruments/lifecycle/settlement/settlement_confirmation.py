"""Settlement discharge confirmation and completion tracking (Sections 14.2 & 14.3)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.types import ObservedEvent
from ..types import _temporal_point
from .types import (
    SettlementActionResult,
    SettlementDateSchedule,
    SettlementLifecycleEventKind,
    SettlementLifecycleStatus,
    SettlementRecordId,
    SettlementState,
)

__all__ = ("confirm_settlement",)


def confirm_settlement(
    state: SettlementState,
    *,
    record_id: SettlementRecordId | str,
    confirmed_at: date | datetime | UTCTimestamp,
    source_id: str,
    cash_payment_date: date | datetime | UTCTimestamp | None = None,
    physical_settlement_date: date | datetime | UTCTimestamp | None = None,
    mark_completed: bool = False,
    evidence_reference: str | None = None,
) -> SettlementActionResult:
    """Confirm actual discharge of a settlement record, updating transfer and completion dates."""
    if not isinstance(state, SettlementState):
        raise TypeError("state must be a SettlementState")
    rid = SettlementRecordId(record_id)
    target = state.get_record(rid)
    if target is None:
        raise KeyError(f"Unknown settlement record_id {str(rid)!r}")
    if target.status in {
        SettlementLifecycleStatus.REVERSED,
        SettlementLifecycleStatus.SUPERSEDED,
        SettlementLifecycleStatus.FAILED,
    }:
        raise ValueError(
            f"Cannot confirm settlement record {str(rid)!r} in status {target.status.value!r}"
        )

    at = _temporal_point(confirmed_at, "confirmed_at")
    assert at is not None
    src = _text(source_id, "source_id")
    cash_pt = _temporal_point(cash_payment_date, "cash_payment_date")
    phys_pt = _temporal_point(physical_settlement_date, "physical_settlement_date")

    rec_status = (
        SettlementLifecycleStatus.COMPLETED
        if mark_completed and not target.is_provisional
        else SettlementLifecycleStatus.CONFIRMED
    )
    updated_dates = target.dates.merge_from(
        SettlementDateSchedule(
            cash_payment_date=cash_pt,
            physical_settlement_date=phys_pt,
            settlement_completion_date=at if rec_status is SettlementLifecycleStatus.COMPLETED else None,
        )
    )
    updated_target = replace(target, status=rec_status, dates=updated_dates)
    updated_records = tuple(
        updated_target if r.record_id == rid else r for r in state.records
    )

    temp_state = replace(state, records=updated_records)
    has_outstanding = len(temp_state.outstanding_obligations()) > 0
    has_failed = any(r.status is SettlementLifecycleStatus.FAILED for r in temp_state.active_records())

    if mark_completed and not has_outstanding and not has_failed and not target.is_provisional:
        state_status = SettlementLifecycleStatus.COMPLETED
        comp_pt = at
    elif has_outstanding:
        state_status = SettlementLifecycleStatus.PARTIALLY_SETTLED
        comp_pt = None
    else:
        state_status = SettlementLifecycleStatus.CONFIRMED
        comp_pt = None

    new_state_dates = state.dates.merge_from(
        SettlementDateSchedule(
            cash_payment_date=cash_pt,
            physical_settlement_date=phys_pt,
            settlement_completion_date=comp_pt,
        )
    )
    new_state = replace(temp_state, status=state_status, dates=new_state_dates)

    obs = ObservedEvent(
        event_id=f"EVT:SETT_CONF:{rid}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.DISCHARGE
        if state_status is SettlementLifecycleStatus.COMPLETED
        else LifecycleEventType.FINAL_SETTLEMENT,
        status=LifecycleEventStatus.COMPLETED
        if state_status is SettlementLifecycleStatus.COMPLETED
        else LifecycleEventStatus.CONFIRMED,
        occurred_at=at,
        source_id=src,
        evidence_reference=evidence_reference,
        payload={
            "settlement_event_kind": SettlementLifecycleEventKind.SETTLEMENT_CONFIRMATION.value,
            "record_id": str(rid),
            "record_status": rec_status.value,
            "state_status": state_status.value,
            "cash_payment_date": cash_pt.isoformat() if cash_pt is not None else None,
            "physical_settlement_date": phys_pt.isoformat() if phys_pt is not None else None,
            "settlement_completion_date": comp_pt.isoformat() if comp_pt is not None else None,
        },
    )
    return SettlementActionResult(
        state=new_state, event=obs.to_lifecycle_event(), record=updated_target
    )
