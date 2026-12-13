"""Partial option exercise validation and tranche processing (Section 13.2)."""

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

__all__ = (
    "validate_partial_exercise_quantity",
    "process_partial_exercise",
)


def validate_partial_exercise_quantity(
    state: ExerciseState,
    requested_quantity: Decimal | int,
) -> Decimal:
    """Validate partial exercise permission, bounds, and minimum exercise multiple."""
    if not isinstance(state, ExerciseState):
        raise TypeError("state must be an ExerciseState")
    if isinstance(requested_quantity, bool) or not isinstance(requested_quantity, (Decimal, int)):
        raise TypeError("requested_quantity must be a Decimal or int")
    req = Decimal(requested_quantity) if isinstance(requested_quantity, int) else requested_quantity
    if not req.is_finite() or req <= 0:
        raise ValueError("requested_quantity must be positive and finite")
    if req > state.remaining_quantity:
        raise ValueError(
            f"requested_quantity ({req}) exceeds remaining_quantity ({state.remaining_quantity})"
        )
    if req < state.remaining_quantity and not state.style_convention.partial_exercise_permitted:
        raise ValueError("Partial exercise is not permitted by ExerciseStyleConvention")
    mult = state.style_convention.minimum_exercise_multiple
    if mult is not None and (req % mult) != 0:
        raise ValueError(
            f"requested_quantity ({req}) is not a multiple of minimum_exercise_multiple ({mult})"
        )
    return req


def process_partial_exercise(
    state: ExerciseState,
    *,
    exercise_id: ExerciseId | str,
    holder_id: str,
    exercise_at: date | datetime | UTCTimestamp,
    exercised_quantity: Decimal | int,
    method: ExerciseMethod | str | None = None,
    notice_id: str | None = None,
    reference_price: Decimal | int | None = None,
    window_spec: ExerciseWindowSpec | None = None,
    deadline: LifecycleDeadline | None = None,
    due_at: TemporalPoint | None = None,
    writer_id: str | None = None,
    source_id: str | None = None,
    evidence_reference: str | None = None,
) -> ExerciseActionResult:
    """Exercise a portion of eligible option rights, leaving the balance exercisable."""
    req = validate_partial_exercise_quantity(state, exercised_quantity)
    elig = check_exercise_eligibility(
        state,
        exercise_at=exercise_at,
        quantity=req,
        window_spec=window_spec,
        deadline=deadline,
    )
    if not elig.eligible:
        raise ValueError("; ".join(elig.reasons))

    rec = ExerciseRecord(
        exercise_id=ExerciseId(exercise_id),
        instrument_id=state.instrument_id,
        holder_id=holder_id,
        exercised_quantity=req,
        quantity_unit=state.quantity_unit,
        exercise_at=exercise_at,  # type: ignore[arg-type]
        style=state.style_convention.style,
        method=ExerciseMethod(method) if method is not None else state.style_convention.method,
        reference_price=reference_price,  # type: ignore[arg-type]
        strike_price=state.strike_price,
        is_partial=(req < state.remaining_quantity),
        notice_id=notice_id,
        source_id=source_id or holder_id,
        evidence_reference=evidence_reference,
    )
    return commit_exercise_execution(state, rec, due_at=due_at, writer_id=writer_id)
