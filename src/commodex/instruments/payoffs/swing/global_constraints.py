"""Global / cumulative volume and exercise-count constraints for swing payoffs (Section 20.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..primitives.types import _exact_decimal
from .execution_state import SwingExecutionState

__all__ = (
    "GlobalSwingConstraint",
    "GlobalConstraintCheck",
    "check_global_constraints",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class GlobalSwingConstraint:
    """Cumulative contractual volume limits ``[Q_min, Q_max]`` and exercise-count bounds."""

    min_cumulative: Decimal = Decimal("0")
    max_cumulative: Decimal | None = None
    max_exercises: int | None = None
    min_exercises: int = 0
    allow_deficiency_with_penalty: bool = False
    allow_excess_with_penalty: bool = False

    def __post_init__(self) -> None:
        lo = _exact_decimal(self.min_cumulative, "min_cumulative")
        if lo < Decimal("0"):
            raise ValueError("min_cumulative must be >= 0")
        object.__setattr__(self, "min_cumulative", lo)
        hi = _exact_decimal(self.max_cumulative, "max_cumulative") if self.max_cumulative is not None else None
        if hi is not None and hi < lo:
            raise ValueError(f"max_cumulative ({hi}) cannot be less than min_cumulative ({lo})")
        object.__setattr__(self, "max_cumulative", hi)
        if isinstance(self.min_exercises, bool) or not isinstance(self.min_exercises, int) or self.min_exercises < 0:
            raise ValueError("min_exercises must be a non-negative integer")
        if self.max_exercises is not None:
            if isinstance(self.max_exercises, bool) or not isinstance(self.max_exercises, int) or self.max_exercises < 0:
                raise ValueError("max_exercises must be a non-negative integer")
            if self.max_exercises < self.min_exercises:
                raise ValueError("max_exercises cannot be less than min_exercises")


@dataclass(frozen=True, slots=True, kw_only=True)
class GlobalConstraintCheck:
    """Feasibility verification outcome for cumulative volume and exercise count."""

    is_feasible: bool
    cumulative_quantity: Decimal
    deficiency_quantity: Decimal = Decimal("0")
    excess_quantity: Decimal = Decimal("0")
    remaining_to_min: Decimal = Decimal("0")
    remaining_headroom_to_max: Decimal | None = None
    remaining_exercises: int | None = None
    violations: tuple[str, ...] = ()


def check_global_constraints(
    state: SwingExecutionState,
    constraint: GlobalSwingConstraint,
    *,
    is_final_step: bool = False,
) -> GlobalConstraintCheck:
    """Verify ``state`` against global cumulative bounds and exercise-count limits."""
    cum = state.cumulative_quantity
    violations: list[str] = []
    deficiency = Decimal("0")
    excess = Decimal("0")

    if constraint.max_cumulative is not None and cum > constraint.max_cumulative:
        excess = cum - constraint.max_cumulative
        if not constraint.allow_excess_with_penalty:
            violations.append(f"GLOBAL_MAX_EXCEEDED: cumulative={cum} > {constraint.max_cumulative}")

    if is_final_step and cum < constraint.min_cumulative:
        deficiency = constraint.min_cumulative - cum
        if not constraint.allow_deficiency_with_penalty:
            violations.append(f"GLOBAL_MIN_NOT_MET: cumulative={cum} < {constraint.min_cumulative}")

    if constraint.max_exercises is not None and state.exercise_count > constraint.max_exercises:
        violations.append(
            f"MAX_EXERCISES_EXCEEDED: exercise_count={state.exercise_count} > {constraint.max_exercises}"
        )

    if is_final_step and state.exercise_count < constraint.min_exercises:
        violations.append(
            f"MIN_EXERCISES_NOT_MET: exercise_count={state.exercise_count} < {constraint.min_exercises}"
        )

    rem_min = max(constraint.min_cumulative - cum, Decimal("0"))
    rem_max = max(constraint.max_cumulative - cum, Decimal("0")) if constraint.max_cumulative is not None else None
    rem_ex = (
        max(constraint.max_exercises - state.exercise_count, 0) if constraint.max_exercises is not None else None
    )

    return GlobalConstraintCheck(
        is_feasible=(len(violations) == 0),
        cumulative_quantity=cum,
        deficiency_quantity=deficiency,
        excess_quantity=excess,
        remaining_to_min=rem_min,
        remaining_headroom_to_max=rem_max,
        remaining_exercises=rem_ex,
        violations=tuple(violations),
    )
