"""Structural, quantity, and outcome validation for option exercise lifecycles (Section 13)."""

from __future__ import annotations

from decimal import Decimal

from .types import (
    AssignmentId,
    ExerciseId,
    ExerciseState,
    OptionLifecycleStatus,
    PositionInstructionId,
)

__all__ = ("validate_exercise_state",)


def validate_exercise_state(state: ExerciseState) -> None:
    """Validate exercise/assignment quantities, unique IDs, outcomes, and lapse invariants."""
    if not isinstance(state, ExerciseState):
        raise TypeError("state must be an ExerciseState")

    seen_ex: dict[ExerciseId, Decimal] = {}
    for ex in state.exercises:
        if ex.instrument_id != state.instrument_id:
            raise ValueError(f"Exercise {str(ex.exercise_id)!r} instrument mismatch")
        if ex.exercise_id in seen_ex:
            raise ValueError(f"Duplicate exercise_id {str(ex.exercise_id)!r}")
        if ex.style is not state.style_convention.style:
            raise ValueError(
                f"Exercise {str(ex.exercise_id)!r} style {ex.style.value!r} does not match "
                f"convention style {state.style_convention.style.value!r}"
            )
        seen_ex[ex.exercise_id] = ex.exercised_quantity

    total_ex = sum(seen_ex.values(), Decimal("0"))
    if total_ex > state.total_quantity:
        raise ValueError(
            f"Cumulative exercised_quantity ({total_ex}) exceeds total_quantity ({state.total_quantity})"
        )

    seen_assign: set[AssignmentId] = set()
    assigned_per_ex: dict[ExerciseId, Decimal] = {}
    for asg in state.assignments:
        if asg.instrument_id != state.instrument_id:
            raise ValueError(f"Assignment {str(asg.assignment_id)!r} instrument mismatch")
        if asg.assignment_id in seen_assign:
            raise ValueError(f"Duplicate assignment_id {str(asg.assignment_id)!r}")
        if asg.exercise_id not in seen_ex:
            raise ValueError(
                f"Assignment {str(asg.assignment_id)!r} references unknown exercise {str(asg.exercise_id)!r}"
            )
        seen_assign.add(asg.assignment_id)
        assigned_per_ex[asg.exercise_id] = (
            assigned_per_ex.get(asg.exercise_id, Decimal("0")) + asg.assigned_quantity
        )

    for ex_id, asg_qty in assigned_per_ex.items():
        if asg_qty > seen_ex[ex_id]:
            raise ValueError(
                f"Assigned quantity ({asg_qty}) exceeds exercised quantity ({seen_ex[ex_id]}) "
                f"for exercise {str(ex_id)!r}"
            )

    seen_pos: set[PositionInstructionId] = set()
    for instr in state.position_instructions:
        if instr.instrument_id != state.instrument_id:
            raise ValueError(f"Position instruction {str(instr.instruction_id)!r} instrument mismatch")
        if instr.instruction_id in seen_pos:
            raise ValueError(f"Duplicate position instruction_id {str(instr.instruction_id)!r}")
        if instr.exercise_id not in seen_ex:
            raise ValueError(
                f"Position instruction {str(instr.instruction_id)!r} references unknown exercise "
                f"{str(instr.exercise_id)!r}"
            )
        seen_pos.add(instr.instruction_id)

    if state.lapse is not None:
        if state.lapse.instrument_id != state.instrument_id:
            raise ValueError("LapseRecord instrument mismatch")
        if total_ex + state.lapse.lapsed_quantity > state.total_quantity:
            raise ValueError(
                f"exercised ({total_ex}) + lapsed ({state.lapse.lapsed_quantity}) exceeds "
                f"total_quantity ({state.total_quantity})"
            )
        if state.status not in {
            OptionLifecycleStatus.LAPSED,
            OptionLifecycleStatus.ABANDONED,
            OptionLifecycleStatus.COMPLETED,
        }:
            raise ValueError(
                f"ExerciseState with LapseRecord must have status LAPSED/ABANDONED/COMPLETED, "
                f"got {state.status.value!r}"
            )
