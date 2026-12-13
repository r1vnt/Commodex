"""Explicit manual option exercise instruction processing (Section 13.2)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ..types import LifecycleDeadline, TemporalPoint
from .eligibility import check_exercise_eligibility
from .exercise_windows import ExerciseWindowSpec
from .outcomes import commit_exercise_execution
from .types import (
    ExerciseActionResult,
    ExerciseId,
    ExerciseMethod,
    ExerciseRecord,
    ExerciseState,
)

__all__ = ("process_manual_exercise",)


def process_manual_exercise(
    state: ExerciseState,
    *,
    exercise_id: ExerciseId | str,
    holder_id: str,
    exercise_at: date | datetime | UTCTimestamp,
    quantity: Decimal | int | None = None,
    notice_id: str | None = None,
    reference_price: Decimal | int | None = None,
    window_spec: ExerciseWindowSpec | None = None,
    deadline: LifecycleDeadline | None = None,
    due_at: TemporalPoint | None = None,
    writer_id: str | None = None,
    source_id: str | None = None,
    evidence_reference: str | None = None,
) -> ExerciseActionResult:
    """Process an explicitly supplied manual option exercise instruction."""
    if not isinstance(state, ExerciseState):
        raise TypeError("state must be an ExerciseState")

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
        style=state.style_convention.style,
        method=ExerciseMethod.MANUAL,
        reference_price=reference_price,  # type: ignore[arg-type]
        strike_price=state.strike_price,
        is_partial=(req_qty < state.remaining_quantity),
        notice_id=notice_id,
        source_id=source_id or holder_id,
        evidence_reference=evidence_reference,
    )
    return commit_exercise_execution(state, rec, due_at=due_at, writer_id=writer_id)
