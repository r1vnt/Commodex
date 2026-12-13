"""American option exercise validation and processing (Section 13.2)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ..types import LifecycleDeadline, TemporalPoint, _temporal_point
from .eligibility import check_exercise_eligibility
from .exercise_windows import ExerciseWindowSpec, is_exercise_window_open
from .outcomes import commit_exercise_execution
from .types import (
    ExerciseActionResult,
    ExerciseId,
    ExerciseMethod,
    ExerciseRecord,
    ExerciseState,
    ExerciseStyle,
    ExerciseStyleConvention,
)

__all__ = (
    "can_exercise_american",
    "exercise_american",
)


def can_exercise_american(
    convention_or_state: ExerciseStyleConvention | ExerciseState,
    reference_time: date | datetime | UTCTimestamp,
    *,
    window_spec: ExerciseWindowSpec | None = None,
) -> bool:
    """Return True if ``reference_time`` lies within an eligible American exercise window."""
    conv = (
        convention_or_state.style_convention
        if isinstance(convention_or_state, ExerciseState)
        else convention_or_state
    )
    if not isinstance(conv, ExerciseStyleConvention):
        raise TypeError("Expected ExerciseStyleConvention or ExerciseState")
    if conv.style is not ExerciseStyle.AMERICAN:
        return False
    ref = _temporal_point(reference_time, "reference_time")
    assert ref is not None
    if window_spec is not None:
        return is_exercise_window_open(window_spec, ref)
    return is_exercise_window_open(conv, ref)


def exercise_american(
    state: ExerciseState,
    *,
    exercise_id: ExerciseId | str,
    holder_id: str,
    exercise_at: date | datetime | UTCTimestamp,
    quantity: Decimal | int | None = None,
    method: ExerciseMethod | str | None = None,
    reference_price: Decimal | int | None = None,
    notice_id: str | None = None,
    window_spec: ExerciseWindowSpec | None = None,
    deadline: LifecycleDeadline | None = None,
    due_at: TemporalPoint | None = None,
    writer_id: str | None = None,
    source_id: str | None = None,
    evidence_reference: str | None = None,
) -> ExerciseActionResult:
    """Process an American option exercise instruction within an eligible exercise window."""
    if not isinstance(state, ExerciseState):
        raise TypeError("state must be an ExerciseState")
    if state.style_convention.style is not ExerciseStyle.AMERICAN:
        raise ValueError(
            f"exercise_american requires ExerciseStyle.AMERICAN, got {state.style_convention.style.value!r}"
        )

    req_qty = state.remaining_quantity if quantity is None else (
        Decimal(quantity) if isinstance(quantity, int) else quantity
    )
    elig = check_exercise_eligibility(
        state,
        exercise_at=exercise_at,
        quantity=req_qty,
        window_spec=window_spec,
        deadline=deadline,
    )
    if not elig.eligible:
        raise ValueError("; ".join(elig.reasons))

    rec = ExerciseRecord(
        exercise_id=ExerciseId(exercise_id),
        instrument_id=state.instrument_id,
        holder_id=holder_id,
        exercised_quantity=req_qty,
        quantity_unit=state.quantity_unit,
        exercise_at=exercise_at,  # type: ignore[arg-type]
        style=ExerciseStyle.AMERICAN,
        method=ExerciseMethod(method) if method is not None else state.style_convention.method,
        reference_price=reference_price,  # type: ignore[arg-type]
        strike_price=state.strike_price,
        is_partial=(req_qty < state.remaining_quantity),
        notice_id=notice_id,
        source_id=source_id or holder_id,
        evidence_reference=evidence_reference,
    )
    return commit_exercise_execution(state, rec, due_at=due_at, writer_id=writer_id)
