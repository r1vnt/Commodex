"""Option assignment recording and deterministic pro-rata allocation (Section 13.2)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.types import ObservedEvent
from ..types import LifecycleEvent, _temporal_point
from .position_creation import (
    create_writer_position_instruction,
    emit_position_creation_event,
)
from .types import (
    AssignmentId,
    AssignmentMethod,
    AssignmentRecord,
    ExerciseActionResult,
    ExerciseId,
    ExerciseState,
    OptionLifecycleStatus,
    PositionCreationInstruction,
)

__all__ = (
    "record_assignment",
    "allocate_pro_rata_assignment",
)


def record_assignment(
    state: ExerciseState,
    *,
    assignment_id: AssignmentId | str,
    exercise_id: ExerciseId | str,
    writer_id: str,
    assigned_quantity: Decimal | int,
    assigned_at: date | datetime | UTCTimestamp,
    source_id: str,
    method: AssignmentMethod | str = AssignmentMethod.CLEARING_HOUSE_SUPPLIED,
    clearing_house_id: str | None = None,
    evidence_reference: str | None = None,
) -> ExerciseActionResult:
    """Record an option assignment allocated to a short writer for a processed exercise."""
    if not isinstance(state, ExerciseState):
        raise TypeError("state must be an ExerciseState")
    aid = AssignmentId(assignment_id)
    if any(a.assignment_id == aid for a in state.assignments):
        raise ValueError(f"Duplicate assignment_id {str(aid)!r}")

    ex_id = ExerciseId(exercise_id)
    exercise = state.get_exercise(ex_id)
    if exercise is None:
        raise KeyError(f"Unknown exercise_id {str(ex_id)!r}")

    qty = Decimal(assigned_quantity) if isinstance(assigned_quantity, int) else assigned_quantity
    already_assigned = sum(
        (a.assigned_quantity for a in state.assignments if a.exercise_id == ex_id),
        Decimal("0"),
    )
    if already_assigned + qty > exercise.exercised_quantity:
        raise ValueError(
            f"Cumulative assigned quantity ({already_assigned + qty}) exceeds exercised quantity "
            f"({exercise.exercised_quantity}) for exercise {str(ex_id)!r}"
        )

    at = _temporal_point(assigned_at, "assigned_at")
    assert at is not None
    src = _text(source_id, "source_id")

    record = AssignmentRecord(
        assignment_id=aid,
        exercise_id=ex_id,
        instrument_id=state.instrument_id,
        writer_id=writer_id,
        assigned_quantity=qty,
        quantity_unit=exercise.quantity_unit,
        assigned_at=at,
        source_id=src,
        method=AssignmentMethod(method),
        clearing_house_id=clearing_house_id,
        evidence_reference=evidence_reference,
    )

    ev_id = f"EVT:ASSIGN:{aid}"
    obs = ObservedEvent(
        event_id=ev_id,
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.ASSIGNMENT,
        status=LifecycleEventStatus.OCCURRED,
        occurred_at=at,
        source_id=src,
        evidence_reference=evidence_reference,
        payload={
            "assignment_id": str(aid),
            "exercise_id": str(ex_id),
            "writer_id": record.writer_id,
            "assigned_quantity": str(record.assigned_quantity),
            "quantity_unit": record.quantity_unit,
            "method": record.method.value,
            "clearing_house_id": record.clearing_house_id,
        },
    )
    primary_ev = obs.to_lifecycle_event()

    new_instructions: list[PositionCreationInstruction] = []
    derived_events: list[LifecycleEvent] = []
    if state.outcome_convention.creates_underlying_position:
        writer_instr = create_writer_position_instruction(
            state,
            exercise,
            writer_id=record.writer_id,
            quantity=record.assigned_quantity,
            assignment_id=aid,
        )
        new_instructions.append(writer_instr)
        derived_events.append(
            emit_position_creation_event(writer_instr, source_event_id=ev_id)
        )

    new_assignments = (*state.assignments, record)
    total_assigned = sum((a.assigned_quantity for a in new_assignments), Decimal("0"))
    new_status = (
        OptionLifecycleStatus.ASSIGNED
        if state.is_fully_exercised and total_assigned >= state.exercised_quantity
        else state.status
    )

    new_state = replace(
        state,
        status=new_status,
        assignments=new_assignments,
        position_instructions=(*state.position_instructions, *new_instructions),
    )
    return ExerciseActionResult(
        state=new_state,
        event=primary_ev,
        derived_events=tuple(derived_events),
    )


def allocate_pro_rata_assignment(
    *,
    exercised_quantity: Decimal | int,
    writer_short_positions: Mapping[str, Decimal | int],
) -> dict[str, Decimal]:
    """Deterministically allocate an exercised quantity pro-rata across short writers."""
    if isinstance(exercised_quantity, bool) or not isinstance(exercised_quantity, (Decimal, int)):
        raise TypeError("exercised_quantity must be a Decimal or int")
    ex_qty = Decimal(exercised_quantity) if isinstance(exercised_quantity, int) else exercised_quantity
    if not ex_qty.is_finite() or ex_qty <= 0:
        raise ValueError("exercised_quantity must be positive and finite")
    if not isinstance(writer_short_positions, Mapping) or not writer_short_positions:
        raise ValueError("writer_short_positions must be a non-empty mapping")

    cleaned: dict[str, Decimal] = {}
    total_short = Decimal("0")
    for writer, pos in writer_short_positions.items():
        wid = _text(writer, "writer_id")
        if isinstance(pos, bool) or not isinstance(pos, (Decimal, int)):
            raise TypeError(f"Short position for writer {wid!r} must be a Decimal or int")
        d = Decimal(pos) if isinstance(pos, int) else pos
        if not d.is_finite() or d < 0:
            raise ValueError(f"Short position for writer {wid!r} must be non-negative and finite")
        cleaned[wid] = d
        total_short += d

    if total_short < ex_qty:
        raise ValueError(
            f"Total short open interest ({total_short}) is less than exercised_quantity ({ex_qty})"
        )
    return {wid: (ex_qty * pos) / total_short for wid, pos in cleaned.items()}
