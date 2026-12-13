"""European option exercise validation and processing (Section 13.2)."""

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
    "can_exercise_european",
    "exercise_european",
)


def can_exercise_european(
    convention_or_state: ExerciseStyleConvention | ExerciseState,
    reference_time: date | datetime | UTCTimestamp,
    *,
    maturity_date: date | None = None,
) -> bool:
    """Return True if ``reference_time`` satisfies European maturity-date exercise rules."""
    conv = (
        convention_or_state.style_convention
        if isinstance(convention_or_state, ExerciseState)
        else convention_or_state
    )
    if not isinstance(conv, ExerciseStyleConvention):
        raise TypeError("Expected ExerciseStyleConvention or ExerciseState")
    if conv.style is not ExerciseStyle.EUROPEAN:
        return False
    ref = _temporal_point(reference_time, "reference_time")
    assert ref is not None
    if maturity_date is not None:
        if type(maturity_date) is not date:
            raise TypeError("maturity_date must be an exact date")
        ref_day = ref if type(ref) is date else ref.value.date()
        if ref_day != maturity_date:
            return False
    return is_exercise_window_open(conv, ref)


def exercise_european(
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
    """Process European exercise at the permitted maturity event."""
    if not isinstance(state, ExerciseState):
        raise TypeError("state must be an ExerciseState")
    if state.style_convention.style is not ExerciseStyle.EUROPEAN:
        raise ValueError(
            f"exercise_european requires ExerciseStyle.EUROPEAN, got {state.style_convention.style.value!r}"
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
        style=ExerciseStyle.EUROPEAN,
        method=ExerciseMethod(method) if method is not None else state.style_convention.method,
        reference_price=reference_price,  # type: ignore[arg-type]
        strike_price=state.strike_price,
        is_partial=(req_qty < state.remaining_quantity),
        notice_id=notice_id,
        source_id=source_id or holder_id,
        evidence_reference=evidence_reference,
    )
    return commit_exercise_execution(state, rec, due_at=due_at, writer_id=writer_id)
