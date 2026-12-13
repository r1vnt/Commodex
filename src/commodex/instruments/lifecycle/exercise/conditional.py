"""Conditional option exercise subject to externally evaluated contractual conditions (Section 13.2)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..types import LifecycleDeadline, TemporalPoint, _opt_text, _temporal_point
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
    "ConditionalExerciseCriteria",
    "process_conditional_exercise",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ConditionalExerciseCriteria:
    """Externally supplied evaluation of a contractual exercise condition (e.g. barrier/trigger)."""

    condition_id: str
    predicate_satisfied: bool
    evaluated_at: TemporalPoint
    source_id: str
    description: str = ""
    evidence_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "condition_id", _text(self.condition_id, "condition_id"))
        if type(self.predicate_satisfied) is not bool:
            raise TypeError("predicate_satisfied must be a bool")
        at = _temporal_point(self.evaluated_at, "evaluated_at")
        if at is None:
            raise ValueError("evaluated_at is required")
        object.__setattr__(self, "evaluated_at", at)
        object.__setattr__(self, "source_id", _text(self.source_id, "source_id"))
        object.__setattr__(
            self, "evidence_reference", _opt_text(self.evidence_reference, "evidence_reference")
        )


def process_conditional_exercise(
    state: ExerciseState,
    *,
    exercise_id: ExerciseId | str,
    holder_id: str,
    exercise_at: date | datetime | UTCTimestamp,
    criteria: ConditionalExerciseCriteria,
    quantity: Decimal | int | None = None,
    notice_id: str | None = None,
    reference_price: Decimal | int | None = None,
    window_spec: ExerciseWindowSpec | None = None,
    deadline: LifecycleDeadline | None = None,
    due_at: TemporalPoint | None = None,
    writer_id: str | None = None,
    evidence_reference: str | None = None,
) -> ExerciseActionResult:
    """Process option exercise only when the externally supplied contractual condition is satisfied."""
    if not isinstance(state, ExerciseState):
        raise TypeError("state must be an ExerciseState")
    if not isinstance(criteria, ConditionalExerciseCriteria):
        raise TypeError("criteria must be a ConditionalExerciseCriteria")
    if not criteria.predicate_satisfied:
        raise ValueError(
            f"Conditional exercise condition {criteria.condition_id!r} is not satisfied"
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
        condition_satisfied=criteria.predicate_satisfied,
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
        method=ExerciseMethod.CONDITIONAL,
        reference_price=reference_price,  # type: ignore[arg-type]
        strike_price=state.strike_price,
        is_partial=(req_qty < state.remaining_quantity),
        notice_id=notice_id,
        condition_satisfied=True,
        source_id=criteria.source_id,
        evidence_reference=evidence_reference or criteria.evidence_reference,
        metadata={
            "condition_id": criteria.condition_id,
            "condition_description": criteria.description,
        },
    )
    return commit_exercise_execution(state, rec, due_at=due_at, writer_id=writer_id)
