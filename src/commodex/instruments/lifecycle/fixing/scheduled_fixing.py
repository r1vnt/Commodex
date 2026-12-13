"""Scheduled fixing series construction and progress tracking (Sections 12.2 & 12.3)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date

from ...specifications.identifiers import InstrumentId
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..types import LifecycleEvent
from .types import (
    FixingEventKind,
    FixingId,
    FixingProgress,
    FixingSlotStatus,
    FixingState,
    ScheduledFixingSlot,
)

__all__ = (
    "create_scheduled_fixings",
    "schedule_fixing_events",
    "get_expected_fixings",
    "get_remaining_fixings",
    "get_fixing_progress",
    "is_pricing_complete",
)


def create_scheduled_fixings(
    instrument_id: InstrumentId | str,
    benchmark_id: str,
    fixing_dates: Iterable[date],
    *,
    calendar_id: str | None = None,
    id_prefix: str = "FIX",
) -> tuple[ScheduledFixingSlot, ...]:
    """Build an ordered tuple of :class:`ScheduledFixingSlot` from Calendar-generated fixing dates."""
    inst = InstrumentId(instrument_id)
    dates = sorted(fixing_dates)
    if not dates:
        raise ValueError("fixing_dates must contain at least one date")
    seen: set[date] = set()
    slots: list[ScheduledFixingSlot] = []
    for idx, d in enumerate(dates, start=1):
        if type(d) is not date:
            raise TypeError("Every element of fixing_dates must be an exact date")
        if d in seen:
            raise ValueError(f"Duplicate fixing date {d.isoformat()!r}")
        seen.add(d)
        slots.append(
            ScheduledFixingSlot(
                fixing_id=FixingId(f"{id_prefix}:{inst}:{idx:03d}:{d.isoformat()}"),
                instrument_id=inst,
                benchmark_id=benchmark_id,
                fixing_date=d,
                sequence_number=idx,
                calendar_id=calendar_id,
            )
        )
    return tuple(slots)


def schedule_fixing_events(state: FixingState) -> tuple[LifecycleEvent, ...]:
    """Emit scheduled lifecycle events (``FIRST_FIXING``, ``FIXING``, ``LAST_FIXING``) for all slots."""
    if not isinstance(state, FixingState):
        raise TypeError("state must be a FixingState")
    ordered = sorted(state.scheduled_fixings, key=lambda s: (s.fixing_date, s.sequence_number))
    total = len(ordered)
    events: list[LifecycleEvent] = []
    for idx, slot in enumerate(ordered):
        if idx == 0 and total > 1:
            ev_type = LifecycleEventType.FIRST_FIXING
        elif idx == total - 1 and total > 1:
            ev_type = LifecycleEventType.LAST_FIXING
        else:
            ev_type = LifecycleEventType.FIXING
        events.append(
            LifecycleEvent(
                event_id=f"EVT:SCHED_FIX:{slot.fixing_id}",
                instrument_id=state.instrument_id,
                event_type=ev_type,
                status=LifecycleEventStatus.SCHEDULED,
                scheduled_at=slot.scheduled_at,
                calendar_id=slot.calendar_id,
                payload={
                    "fixing_event_kind": FixingEventKind.SCHEDULED_FIXING.value,
                    "fixing_id": str(slot.fixing_id),
                    "benchmark_id": slot.benchmark_id,
                    "fixing_date": slot.fixing_date.isoformat(),
                    "sequence_number": slot.sequence_number,
                },
            )
        )
    return tuple(events)


def get_expected_fixings(state: FixingState) -> tuple[ScheduledFixingSlot, ...]:
    """Return all scheduled expected fixing slots in chronological order."""
    if not isinstance(state, FixingState):
        raise TypeError("state must be a FixingState")
    return tuple(sorted(state.scheduled_fixings, key=lambda s: (s.fixing_date, s.sequence_number)))


def get_remaining_fixings(
    state: FixingState,
    *,
    require_replacement_for_rejected: bool | None = None,
) -> tuple[ScheduledFixingSlot, ...]:
    """Return scheduled fixing slots that are still outstanding.

    If ``require_replacement_for_rejected`` is True (explicitly or via ``state``),
    slots whose active observation was rejected remain outstanding until replaced.
    """
    if not isinstance(state, FixingState):
        raise TypeError("state must be a FixingState")
    replace_rejected = (
        state.require_replacement_for_rejected
        if require_replacement_for_rejected is None
        else require_replacement_for_rejected
    )
    remaining: list[ScheduledFixingSlot] = []
    for slot in get_expected_fixings(state):
        if slot.status in {
            FixingSlotStatus.SCHEDULED,
            FixingSlotStatus.MISSING,
            FixingSlotStatus.DISRUPTED,
        }:
            remaining.append(slot)
        elif replace_rejected and slot.status is FixingSlotStatus.REJECTED:
            remaining.append(slot)
    return tuple(remaining)


def get_fixing_progress(
    state: FixingState,
    *,
    require_replacement_for_rejected: bool | None = None,
) -> FixingProgress:
    """Compute the exact :class:`FixingProgress` summary for ``state`` (Section 12.3)."""
    if not isinstance(state, FixingState):
        raise TypeError("state must be a FixingState")
    replace_rejected = (
        state.require_replacement_for_rejected
        if require_replacement_for_rejected is None
        else require_replacement_for_rejected
    )
    slots = state.scheduled_fixings
    expected = len(slots)
    received = sum(
        1
        for s in slots
        if s.status in {FixingSlotStatus.RECEIVED, FixingSlotStatus.ACCEPTED, FixingSlotStatus.REJECTED}
    )
    accepted = sum(1 for s in slots if s.status is FixingSlotStatus.ACCEPTED)
    rejected = sum(1 for s in slots if s.status is FixingSlotStatus.REJECTED)
    missing = sum(1 for s in slots if s.status is FixingSlotStatus.MISSING)
    disrupted = sum(1 for s in slots if s.status is FixingSlotStatus.DISRUPTED)
    outstanding = len(
        get_remaining_fixings(
            state, require_replacement_for_rejected=replace_rejected
        )
    )
    return FixingProgress(
        expected_fixings=expected,
        received_fixings=received,
        accepted_fixings=accepted,
        outstanding_fixings=outstanding,
        rejected_fixings=rejected,
        missing_fixings=missing,
        disrupted_fixings=disrupted,
        require_replacement_for_rejected=replace_rejected,
    )


def is_pricing_complete(
    state: FixingState,
    *,
    require_replacement_for_rejected: bool | None = None,
) -> bool:
    """Return True when all required fixings have been resolved and no unconfirmed observations remain."""
    if not isinstance(state, FixingState):
        raise TypeError("state must be a FixingState")
    if not state.scheduled_fixings:
        return False
    progress = get_fixing_progress(
        state, require_replacement_for_rejected=require_replacement_for_rejected
    )
    if progress.outstanding_fixings > 0:
        return False
    # Every received fixing must be either accepted or (if replacement not required) explicitly rejected
    pending_confirmation = any(
        s.status is FixingSlotStatus.RECEIVED for s in state.scheduled_fixings
    )
    if pending_confirmation:
        return False
    if state.fixing_convention is not None and state.fixing_convention.min_required_fixings is not None:
        return progress.accepted_fixings >= state.fixing_convention.min_required_fixings
    return progress.accepted_fixings > 0
