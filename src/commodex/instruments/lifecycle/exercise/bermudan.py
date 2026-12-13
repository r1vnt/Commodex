"""Bermudan option exercise validation and processing (Section 13.2)."""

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
    "get_bermudan_exercise_dates",
    "can_exercise_bermudan",
    "exercise_bermudan",
)


def get_bermudan_exercise_dates(
    convention_or_state: ExerciseStyleConvention | ExerciseState,
) -> tuple[date, ...]:
    """Return the ordered contractual exercise dates for a Bermudan option."""
    conv = (
        convention_or_state.style_convention
        if isinstance(convention_or_state, ExerciseState)
        else convention_or_state
    )
    if not isinstance(conv, ExerciseStyleConvention):
        raise TypeError("Expected ExerciseStyleConvention or ExerciseState")
    if conv.style is not ExerciseStyle.BERMUDAN:
        raise ValueError(f"Expected ExerciseStyle.BERMUDAN, got {conv.style.value!r}")
    return conv.exercise_dates


def can_exercise_bermudan(
    convention_or_state: ExerciseStyleConvention | ExerciseState,
    reference_time: date | datetime | UTCTimestamp,
) -> bool:
    """Return True if ``reference_time`` falls on an eligible scheduled Bermudan exercise date."""
    conv = (
        convention_or_state.style_convention
        if isinstance(convention_or_state, ExerciseState)
        else convention_or_state
    )
    if not isinstance(conv, ExerciseStyleConvention):
        raise TypeError("Expected ExerciseStyleConvention or ExerciseState")
    if conv.style is not ExerciseStyle.BERMUDAN:
        return False
    ref = _temporal_point(reference_time, "reference_time")
    assert ref is not None
    return is_exercise_window_open(conv, ref)


def exercise_bermudan(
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
    """Process a Bermudan option exercise on an eligible scheduled exercise date."""
    if not isinstance(state, ExerciseState):
        raise TypeError("state must be an ExerciseState")
    if state.style_convention.style is not ExerciseStyle.BERMUDAN:
        raise ValueError(
            f"exercise_bermudan requires ExerciseStyle.BERMUDAN, got {state.style_convention.style.value!r}"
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
        style=ExerciseStyle.BERMUDAN,
        method=ExerciseMethod(method) if method is not None else state.style_convention.method,
        reference_price=reference_price,  # type: ignore[arg-type]
        strike_price=state.strike_price,
        is_partial=(req_qty < state.remaining_quantity),
        notice_id=notice_id,
        source_id=source_id or holder_id,
        evidence_reference=evidence_reference,
    )
    return commit_exercise_execution(state, rec, due_at=due_at, writer_id=writer_id)
