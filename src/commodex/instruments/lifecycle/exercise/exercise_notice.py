"""Option exercise instruction notice submission delegating to lifecycle/notices/ (Section 13.2)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.types import ObservedEvent
from ..notices.exercise_notice import create_exercise_notice
from ..notices.types import NoticeId
from ..types import LifecycleDeadline, _temporal_point
from .eligibility import check_exercise_eligibility
from .exercise_windows import ExerciseWindowSpec
from .types import ExerciseActionResult, ExerciseState

__all__ = ("submit_exercise_notice",)


def submit_exercise_notice(
    state: ExerciseState,
    *,
    notice_id: NoticeId | str,
    holder_id: str,
    notice_at: date | datetime | UTCTimestamp,
    quantity: Decimal | int,
    exercise_mode: str = "manual",
    recipient_id: str | None = None,
    window_spec: ExerciseWindowSpec | None = None,
    deadline: LifecycleDeadline | None = None,
    source_id: str | None = None,
    evidence_reference: str | None = None,
) -> ExerciseActionResult:
    """Validate and record an option exercise notice on ``state`` using ``lifecycle.notices``."""
    if not isinstance(state, ExerciseState):
        raise TypeError("state must be an ExerciseState")
    nid = NoticeId(notice_id)
    if any(n.notice_id == nid for n in state.notices):
        raise ValueError(f"Duplicate exercise notice_id {str(nid)!r}")

    elig = check_exercise_eligibility(
        state,
        exercise_at=notice_at,
        quantity=quantity,
        window_spec=window_spec,
        deadline=deadline,
    )
    if not elig.eligible:
        raise ValueError("; ".join(elig.reasons))

    at = _temporal_point(notice_at, "notice_at")
    assert at is not None
    notice = create_exercise_notice(
        notice_id=nid,
        instrument_id=state.instrument_id,
        holder_id=holder_id,
        notice_at=at,
        quantity=quantity,
        quantity_unit=state.quantity_unit,
        exercise_mode=exercise_mode,
        recipient_id=recipient_id,
        source_id=source_id or holder_id,
    )
    new_state = replace(state, notices=(*state.notices, notice))

    obs = ObservedEvent(
        event_id=f"EVT:EX_NOTICE:{nid}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.EXERCISE,
        status=LifecycleEventStatus.PENDING,
        occurred_at=at,
        source_id=source_id or holder_id,
        evidence_reference=evidence_reference,
        payload={
            "notice_id": str(nid),
            "holder_id": holder_id,
            "quantity": str(notice.quantity),
            "quantity_unit": notice.quantity_unit,
            "exercise_mode": exercise_mode,
        },
    )
    return ExerciseActionResult(state=new_state, event=obs.to_lifecycle_event())
