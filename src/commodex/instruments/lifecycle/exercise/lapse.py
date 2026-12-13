"""Unexercised option lapse and contrary abandonment recording (Section 13.2)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.types import ObservedEvent
from ..types import _temporal_point
from .types import (
    ExerciseActionResult,
    ExerciseState,
    LapseRecord,
    OptionLifecycleStatus,
)

__all__ = ("record_lapse",)


def record_lapse(
    state: ExerciseState,
    *,
    lapse_id: str,
    lapsed_at: date | datetime | UTCTimestamp,
    reason: str = "Expired unexercised",
    is_contrary_abandonment: bool = False,
    source_id: str = "expiry_processor",
    evidence_reference: str | None = None,
) -> ExerciseActionResult:
    """Record unexercised expiration (or contrary abandonment) of all remaining option rights."""
    if not isinstance(state, ExerciseState):
        raise TypeError("state must be an ExerciseState")
    if state.lapse is not None:
        raise ValueError("Option has already lapsed or been abandoned")
    if state.remaining_quantity <= 0:
        raise ValueError("Cannot record lapse: option quantity is already fully exercised")
    if is_contrary_abandonment and not state.style_convention.allows_abandonment:
        raise ValueError(
            "Contrary abandonment is not permitted under ExerciseStyleConvention.allows_abandonment=False"
        )

    at = _temporal_point(lapsed_at, "lapsed_at")
    assert at is not None
    src = _text(source_id, "source_id")
    rem = state.remaining_quantity

    lapse = LapseRecord(
        lapse_id=lapse_id,
        instrument_id=state.instrument_id,
        lapsed_quantity=rem,
        quantity_unit=state.quantity_unit,
        lapsed_at=at,
        reason=reason,
        is_contrary_abandonment=is_contrary_abandonment,
        source_id=src,
        evidence_reference=evidence_reference,
    )
    new_status = (
        OptionLifecycleStatus.ABANDONED
        if is_contrary_abandonment
        else OptionLifecycleStatus.LAPSED
    )
    new_state = replace(state, status=new_status, lapse=lapse)

    obs = ObservedEvent(
        event_id=f"EVT:LAPSE:{lapse.lapse_id}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.LAPSE,
        status=LifecycleEventStatus.COMPLETED,
        occurred_at=at,
        source_id=src,
        evidence_reference=evidence_reference,
        payload={
            "lapse_id": lapse.lapse_id,
            "lapsed_quantity": str(lapse.lapsed_quantity),
            "quantity_unit": lapse.quantity_unit,
            "is_contrary_abandonment": is_contrary_abandonment,
            "reason": lapse.reason,
        },
    )
    return ExerciseActionResult(state=new_state, event=obs.to_lifecycle_event())
