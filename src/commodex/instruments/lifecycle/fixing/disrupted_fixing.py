"""Disrupted fixing recording, postponement, and fallback tracking (Section 12.2)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.types import ObservedEvent
from ..types import _opt_text, _temporal_point
from .types import (
    FixingActionResult,
    FixingEventKind,
    FixingId,
    FixingSlotStatus,
    FixingState,
    ScheduledFixingSlot,
)

__all__ = (
    "record_disrupted_fixing",
    "get_disrupted_fixings",
)


def record_disrupted_fixing(
    state: FixingState,
    *,
    recorded_at: date | datetime | UTCTimestamp,
    reason: str,
    source_id: str,
    fixing_id: FixingId | str | None = None,
    fixing_date: date | None = None,
    postponed_to_date: date | None = None,
    substitute_benchmark_id: str | None = None,
    evidence_reference: str | None = None,
) -> FixingActionResult:
    """Record a market/benchmark disruption on a scheduled fixing slot."""
    if not isinstance(state, FixingState):
        raise TypeError("state must be a FixingState")
    if fixing_id is not None:
        slot = state.get_slot(fixing_id)
        if slot is None:
            raise KeyError(f"Unknown fixing_id {str(fixing_id)!r}")
    elif fixing_date is not None:
        slot = state.get_slot_by_date(fixing_date)
        if slot is None:
            raise KeyError(f"No scheduled fixing slot matches date {fixing_date.isoformat()!r}")
    else:
        raise ValueError("Either fixing_id or fixing_date must be supplied")

    at = _temporal_point(recorded_at, "recorded_at")
    assert at is not None
    why = _text(reason, "reason")
    src = _text(source_id, "source_id")
    sub = _opt_text(substitute_benchmark_id, "substitute_benchmark_id")
    if postponed_to_date is not None:
        if type(postponed_to_date) is not date:
            raise TypeError("postponed_to_date must be an exact date")
        if postponed_to_date <= slot.fixing_date:
            raise ValueError("postponed_to_date must follow the original fixing_date")

    updated_slots = tuple(
        replace(
            s,
            status=FixingSlotStatus.DISRUPTED,
            postponed_to_date=postponed_to_date or s.postponed_to_date,
            substitute_benchmark_id=sub or s.substitute_benchmark_id,
            disruption_reason=why,
        )
        if s.fixing_id == slot.fixing_id
        else s
        for s in state.scheduled_fixings
    )
    new_state = replace(state, scheduled_fixings=updated_slots)

    policy_val = (
        state.fixing_convention.disruption_policy.value
        if state.fixing_convention is not None
        else None
    )
    obs = ObservedEvent(
        event_id=f"EVT:FIX_DISR:{slot.fixing_id}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.FIXING,
        status=LifecycleEventStatus.DEFERRED,
        occurred_at=at,
        source_id=src,
        evidence_reference=evidence_reference,
        payload={
            "fixing_event_kind": FixingEventKind.MISSING_FIXING.value,
            "disrupted": True,
            "fixing_id": str(slot.fixing_id),
            "fixing_date": slot.fixing_date.isoformat(),
            "postponed_to_date": postponed_to_date.isoformat() if postponed_to_date else None,
            "disruption_policy": policy_val,
            "substitute_benchmark_id": sub,
            "reason": why,
        },
    )
    return FixingActionResult(state=new_state, event=obs.to_lifecycle_event())


def get_disrupted_fixings(state: FixingState) -> tuple[ScheduledFixingSlot, ...]:
    """Return all scheduled fixing slots currently marked ``DISRUPTED``."""
    if not isinstance(state, FixingState):
        raise TypeError("state must be a FixingState")
    return tuple(s for s in state.scheduled_fixings if s.status is FixingSlotStatus.DISRUPTED)
