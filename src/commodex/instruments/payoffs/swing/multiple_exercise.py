"""Multiple-exercise swing payoff with explicit maximum exercise-count limit (Section 20.1)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import BaseSwingPayoff

__all__ = ("MultipleExerciseSwingPayoff",)


@dataclass(frozen=True, kw_only=True)
class MultipleExerciseSwingPayoff(BaseSwingPayoff):
    """Swing option limiting the total number of non-zero / non-baseline exercise actions via ``max_exercises``."""

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.global_constraint.max_exercises is None:
            raise ValueError("MultipleExerciseSwingPayoff requires global_constraint.max_exercises")
