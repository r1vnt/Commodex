"""Settlement due-date resolution (delegated to Core Calendar) and due-state transition (Section 14.2)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta

from ....core.calendar.business_days import BusinessDayCalendar, offset_business_days
from ....core.calendar.types import CalendarDefinition, UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.types import ObservedEvent
from ..types import _temporal_point
from .types import (
    SettlementActionResult,
    SettlementDateSchedule,
    SettlementLifecycleStatus,
    SettlementRecordId,
    SettlementState,
)

__all__ = (
    "resolve_settlement_due_date",
    "mark_settlement_due",
)


def resolve_settlement_due_date(
    anchor_date: date,
    *,
    lag_days: int = 0,
    calendar: CalendarDefinition | BusinessDayCalendar | None = None,
    use_business_days: bool = True,
) -> date:
    """Resolve the contractual settlement due date from an anchor date via Core Calendar."""
    if type(anchor_date) is not date:
        raise TypeError("anchor_date must be an exact date")
    if isinstance(lag_days, bool) or not isinstance(lag_days, int) or lag_days < 0:
        raise ValueError("lag_days must be a non-negative integer")
    if lag_days == 0:
        return anchor_date
    if use_business_days:
        if calendar is None:
            raise ValueError("A Core Calendar is required when use_business_days=True and lag_days > 0")
        return offset_business_days(anchor_date, lag_days, calendar)
    return anchor_date + timedelta(days=lag_days)


def mark_settlement_due(
    state: SettlementState,
    *,
    record_id: SettlementRecordId | str,
    due_at: date | datetime | UTCTimestamp,
    source_id: str = "settlement_scheduler",
    evidence_reference: str | None = None,
) -> SettlementActionResult:
    """Transition a calculated settlement record to ``DUE`` on its settlement due date."""
    if not isinstance(state, SettlementState):
        raise TypeError("state must be a SettlementState")
    rid = SettlementRecordId(record_id)
    target = state.get_record(rid)
    if target is None:
        raise KeyError(f"Unknown settlement record_id {str(rid)!r}")
    if target.status in {
        SettlementLifecycleStatus.COMPLETED,
        SettlementLifecycleStatus.REVERSED,
        SettlementLifecycleStatus.SUPERSEDED,
    }:
        raise ValueError(f"Cannot mark settlement {str(rid)!r} DUE from status {target.status.value!r}")

    at = _temporal_point(due_at, "due_at")
    assert at is not None
    src = _text(source_id, "source_id")

    updated_target = replace(
        target,
        status=SettlementLifecycleStatus.DUE,
        dates=target.dates.merge_from(SettlementDateSchedule(settlement_due_date=at)),
    )
    updated_records = tuple(
        updated_target if r.record_id == rid else r for r in state.records
    )
    new_dates = state.dates.merge_from(SettlementDateSchedule(settlement_due_date=at))
    new_state = replace(
        state,
        status=SettlementLifecycleStatus.DUE,
        dates=new_dates,
        records=updated_records,
    )

    obs = ObservedEvent(
        event_id=f"EVT:SETT_DUE:{rid}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.PAYMENT_DUE,
        status=LifecycleEventStatus.DUE,
        occurred_at=at,
        source_id=src,
        evidence_reference=evidence_reference,
        payload={
            "record_id": str(rid),
            "settlement_due_date": at.isoformat(),
        },
    )
    return SettlementActionResult(state=new_state, event=obs.to_lifecycle_event(), record=updated_target)
