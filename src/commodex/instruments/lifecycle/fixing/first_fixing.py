"""First scheduled fixing lookup and event emission (Section 12.2)."""

from __future__ import annotations

from ..enums import LifecycleEventStatus, LifecycleEventType
from ..types import LifecycleEvent
from .types import FixingEventKind, FixingState, ScheduledFixingSlot

__all__ = (
    "get_first_fixing",
    "schedule_first_fixing_event",
)


def get_first_fixing(state: FixingState) -> ScheduledFixingSlot | None:
    """Return the earliest scheduled fixing slot in ``state``, if any."""
    if not isinstance(state, FixingState):
        raise TypeError("state must be a FixingState")
    if not state.scheduled_fixings:
        return None
    return min(state.scheduled_fixings, key=lambda s: (s.fixing_date, s.sequence_number))


def schedule_first_fixing_event(
    state: FixingState,
    *,
    event_id: str | None = None,
) -> LifecycleEvent:
    """Create the scheduled ``FIRST_FIXING`` lifecycle event for ``state``."""
    first = get_first_fixing(state)
    if first is None:
        raise ValueError("Cannot schedule first fixing event without scheduled_fixings")
    return LifecycleEvent(
        event_id=event_id or f"EVT:FIRST_FIX:{first.fixing_id}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.FIRST_FIXING,
        status=LifecycleEventStatus.SCHEDULED,
        scheduled_at=first.scheduled_at,
        calendar_id=first.calendar_id,
        payload={
            "fixing_event_kind": FixingEventKind.SCHEDULED_FIXING.value,
            "fixing_id": str(first.fixing_id),
            "benchmark_id": first.benchmark_id,
            "fixing_date": first.fixing_date.isoformat(),
            "sequence_number": first.sequence_number,
        },
    )
