"""Immutable exercise history state for multi-exercise and swing contracts (Section 31.2)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from ..types import _req_utc

__all__ = (
    "ExerciseRecord",
    "ExerciseHistoryState",
    "record_exercise",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ExerciseRecord:
    """Single confirmed or hypothetical exercise event contributing to payoff state."""

    decision_id: str
    exercised_at: datetime
    quantity: Decimal
    lifecycle_event_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "decision_id", _text(self.decision_id, "decision_id"))
        object.__setattr__(self, "exercised_at", _req_utc(self.exercised_at, "exercised_at"))
        q = _exact_decimal(self.quantity, "quantity")
        if q < Decimal("0"):
            raise ValueError(f"ExerciseRecord.quantity must be >= 0 (got {q})")
        object.__setattr__(self, "quantity", q)
        if self.lifecycle_event_id is not None:
            object.__setattr__(self, "lifecycle_event_id", _text(self.lifecycle_event_id, "lifecycle_event_id"))


@dataclass(frozen=True, slots=True, kw_only=True)
class ExerciseHistoryState:
    """Immutable running summary of contractual exercise history and remaining rights."""

    records: tuple[ExerciseRecord, ...] = ()
    max_exercises: int | None = None
    max_cumulative_quantity: Decimal | None = None

    def __post_init__(self) -> None:
        rs = tuple(self.records)
        if self.max_exercises is not None and (
            isinstance(self.max_exercises, bool) or not isinstance(self.max_exercises, int) or self.max_exercises < 0
        ):
            raise ValueError("max_exercises must be a non-negative int or None")
        if self.max_cumulative_quantity is not None:
            mq = _exact_decimal(self.max_cumulative_quantity, "max_cumulative_quantity")
            if mq < Decimal("0"):
                raise ValueError("max_cumulative_quantity must be >= 0")
            object.__setattr__(self, "max_cumulative_quantity", mq)
        object.__setattr__(self, "records", rs)

    @property
    def exercise_count(self) -> int:
        return len(self.records)

    @property
    def cumulative_quantity(self) -> Decimal:
        return sum((r.quantity for r in self.records), Decimal("0"))

    @property
    def remaining_exercises(self) -> int | None:
        return None if self.max_exercises is None else max(0, self.max_exercises - self.exercise_count)

    @property
    def remaining_quantity(self) -> Decimal | None:
        return (
            None
            if self.max_cumulative_quantity is None
            else max(Decimal("0"), self.max_cumulative_quantity - self.cumulative_quantity)
        )


def record_exercise(
    state: ExerciseHistoryState,
    record: ExerciseRecord,
) -> ExerciseHistoryState:
    """Pure transition appending ``record`` after checking count and cumulative quantity limits."""
    if state.max_exercises is not None and state.exercise_count + 1 > state.max_exercises:
        raise ValueError(f"Exercise count ({state.exercise_count + 1}) exceeds max_exercises ({state.max_exercises})")
    new_qty = state.cumulative_quantity + record.quantity
    if state.max_cumulative_quantity is not None and new_qty > state.max_cumulative_quantity:
        raise ValueError(
            f"Cumulative exercised quantity ({new_qty}) exceeds max_cumulative_quantity ({state.max_cumulative_quantity})"
        )
    return ExerciseHistoryState(
        records=state.records + (record,),
        max_exercises=state.max_exercises,
        max_cumulative_quantity=state.max_cumulative_quantity,
    )
