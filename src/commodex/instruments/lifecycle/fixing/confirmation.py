"""Contractual fixing observation acceptance and rejection (Section 12.2)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ....core.conventions.settlement.fixing import FixingStatus
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.types import ObservedEvent
from ..types import _temporal_point
from .types import (
    FixingActionResult,
    FixingEventKind,
    FixingSlotStatus,
    FixingState,
)

__all__ = (
    "accept_fixing",
    "reject_fixing",
)


def accept_fixing(
    state: FixingState,
    *,
    observation_id: str,
    accepted_at: date | datetime | UTCTimestamp,
    source_id: str,
    evidence_reference: str | None = None,
) -> FixingActionResult:
    """Confirm that an externally supplied observation satisfies contractual requirements."""
    if not isinstance(state, FixingState):
        raise TypeError("state must be a FixingState")
    target = state.get_observation(observation_id)
    if target is None:
        raise KeyError(f"Unknown observation_id {observation_id!r}")
    if target.slot_status in {FixingSlotStatus.CORRECTED, FixingSlotStatus.REJECTED}:
        raise ValueError(
            f"Cannot accept observation {observation_id!r} in status {target.slot_status.value!r}"
        )

    if (
        state.fixing_convention is not None
        and not state.fixing_convention.allow_preliminary
        and target.fixing_status is FixingStatus.PRELIMINARY
    ):
        raise ValueError(
            f"Observation {observation_id!r} is PRELIMINARY and cannot be accepted when "
            "FixingConvention.allow_preliminary=False"
        )

    at = _temporal_point(accepted_at, "accepted_at")
    assert at is not None
    src = _text(source_id, "source_id")

    updated_obs = tuple(
        replace(o, slot_status=FixingSlotStatus.ACCEPTED)
        if o.observation_id == observation_id
        else o
        for o in state.observations
    )
    updated_slots = tuple(
        replace(s, status=FixingSlotStatus.ACCEPTED) if s.fixing_id == target.fixing_id else s
        for s in state.scheduled_fixings
    )
    new_state = replace(state, scheduled_fixings=updated_slots, observations=updated_obs)

    obs = ObservedEvent(
        event_id=f"EVT:FIX_ACC:{observation_id}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.FIXING,
        status=LifecycleEventStatus.CONFIRMED,
        occurred_at=at,
        source_id=src,
        evidence_reference=evidence_reference,
        payload={
            "fixing_event_kind": FixingEventKind.FIXING_ACCEPTED.value,
            "observation_id": observation_id,
            "fixing_id": str(target.fixing_id),
            "price": str(target.price),
        },
    )
    return FixingActionResult(state=new_state, event=obs.to_lifecycle_event())


def reject_fixing(
    state: FixingState,
    *,
    observation_id: str,
    rejected_at: date | datetime | UTCTimestamp,
    reason: str,
    source_id: str,
    evidence_reference: str | None = None,
) -> FixingActionResult:
    """Reject a received observation that fails contractual validation requirements."""
    if not isinstance(state, FixingState):
        raise TypeError("state must be a FixingState")
    target = state.get_observation(observation_id)
    if target is None:
        raise KeyError(f"Unknown observation_id {observation_id!r}")
    if target.slot_status is FixingSlotStatus.CORRECTED:
        raise ValueError(f"Cannot reject superseded observation {observation_id!r}")

    at = _temporal_point(rejected_at, "rejected_at")
    assert at is not None
    why = _text(reason, "reason")
    src = _text(source_id, "source_id")

    updated_obs = tuple(
        replace(o, slot_status=FixingSlotStatus.REJECTED, rejection_reason=why)
        if o.observation_id == observation_id
        else o
        for o in state.observations
    )
    updated_slots = tuple(
        replace(s, status=FixingSlotStatus.REJECTED) if s.fixing_id == target.fixing_id else s
        for s in state.scheduled_fixings
    )
    new_state = replace(state, scheduled_fixings=updated_slots, observations=updated_obs)

    obs = ObservedEvent(
        event_id=f"EVT:FIX_REJ:{observation_id}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.FIXING,
        status=LifecycleEventStatus.FAILED,
        occurred_at=at,
        source_id=src,
        evidence_reference=evidence_reference,
        payload={
            "fixing_event_kind": FixingEventKind.FIXING_REJECTED.value,
            "observation_id": observation_id,
            "fixing_id": str(target.fixing_id),
            "reason": why,
        },
    )
    return FixingActionResult(state=new_state, event=obs.to_lifecycle_event())
