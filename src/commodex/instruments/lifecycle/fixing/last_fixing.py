"""Last scheduled fixing lookup and event emission (Section 12.2)."""

from __future__ import annotations

from ..enums import LifecycleEventStatus, LifecycleEventType
from ..types import LifecycleEvent
from .types import FixingEventKind, FixingState, ScheduledFixingSlot

__all__ = (
    "get_last_fixing",
    "schedule_last_fixing_event",
)


def get_last_fixing(state: FixingState) -> ScheduledFixingSlot | None:
    """Return the latest scheduled fixing slot in ``state``, if any."""
    if not isinstance(state, FixingState):
        raise TypeError("state must be a FixingState")
    if not state.scheduled_fixings:
        return None
    return max(state.scheduled_fixings, key=lambda s: (s.fixing_date, s.sequence_number))


def schedule_last_fixing_event(
    state: FixingState,
    *,
    event_id: str | None = None,
) -> LifecycleEvent:
    """Create the scheduled ``LAST_FIXING`` lifecycle event for ``state``."""
    last = get_last_fixing(state)
    if last is None:
        raise ValueError("Cannot schedule last fixing event without scheduled_fixings")
    return LifecycleEvent(
        event_id=event_id or f"EVT:LAST_FIX:{last.fixing_id}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.LAST_FIXING,
        status=LifecycleEventStatus.SCHEDULED,
        scheduled_at=last.scheduled_at,
        calendar_id=last.calendar_id,
        payload={
            "fixing_event_kind": FixingEventKind.SCHEDULED_FIXING.value,
            "fixing_id": str(last.fixing_id),
            "benchmark_id": last.benchmark_id,
            "fixing_date": last.fixing_date.isoformat(),
            "sequence_number": last.sequence_number,
        },
    )
