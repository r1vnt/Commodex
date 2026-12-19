"""Dynamic state-dependent feasible-range calculation for sequential swing actions (Section 20.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..primitives.types import _exact_decimal
from .daily_constraints import DailySwingConstraint, compute_daily_feasible_bounds
from .execution_state import SwingExecutionState
from .global_constraints import GlobalSwingConstraint

__all__ = (
    "DynamicFeasibleRange",
    "compute_dynamic_feasible_range",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class DynamicFeasibleRange:
    """Exact feasible volume interval ``[feasible_min, feasible_max]`` at step ``t`` given prior state."""

    feasible_min: Decimal
    feasible_max: Decimal
    is_non_empty: bool
    daily_min: Decimal
    daily_max: Decimal
    global_tightened_min: Decimal
    global_tightened_max: Decimal | None
    remaining_exercises: int | None


def compute_dynamic_feasible_range(
    state: SwingExecutionState,
    daily_constraint: DailySwingConstraint,
    global_constraint: GlobalSwingConstraint,
    *,
    remaining_future_min_sum: Decimal = Decimal("0"),
    remaining_future_max_sum: Decimal | None = None,
) -> DynamicFeasibleRange:
    """Compute exact feasible range at step ``t`` incorporating prior cumulative volume, ramp, and future lookahead.

    Ensures future feasibility:
    - To still reach ``Q_min``: ``q_t >= Q_min - Q_cum - sum_{s>t} q_s^max``
    - To not breach ``Q_max``: ``q_t <= Q_max - Q_cum - sum_{s>t} q_s^min``
    - Respects ramp limits from ``state.last_quantity`` and ``max_exercises``.
    """
    fut_min = _exact_decimal(remaining_future_min_sum, "remaining_future_min_sum")
    fut_max = (
        _exact_decimal(remaining_future_max_sum, "remaining_future_max_sum")
        if remaining_future_max_sum is not None
        else None
    )

    d_lo, d_hi = compute_daily_feasible_bounds(daily_constraint, last_quantity=state.last_quantity)

    # Tighten lower bound so Q_min remains achievable over remaining periods
    if fut_max is not None and not global_constraint.allow_deficiency_with_penalty:
        g_min = max(Decimal("0"), global_constraint.min_cumulative - state.cumulative_quantity - fut_max)
    else:
        g_min = Decimal("0")

    # Tighten upper bound so Q_max is not breached even if future periods take only their minimum
    if global_constraint.max_cumulative is not None and not global_constraint.allow_excess_with_penalty:
        g_max: Decimal | None = max(Decimal("0"), global_constraint.max_cumulative - state.cumulative_quantity - fut_min)
    else:
        g_max = None

    eff_lo = max(d_lo, g_min)
    eff_hi = min(d_hi, g_max) if g_max is not None else d_hi

    rem_ex: int | None = None
    if global_constraint.max_exercises is not None:
        rem_ex = max(global_constraint.max_exercises - state.exercise_count, 0)
        if rem_ex == 0:
            # No exercise rights remaining: only baseline (or 0) is feasible
            fallback = daily_constraint.baseline_quantity if daily_constraint.baseline_quantity is not None else Decimal("0")
            eff_lo = fallback
            eff_hi = fallback

    return DynamicFeasibleRange(
        feasible_min=eff_lo,
        feasible_max=eff_hi,
        is_non_empty=(eff_lo <= eff_hi),
        daily_min=d_lo,
        daily_max=d_hi,
        global_tightened_min=g_min,
        global_tightened_max=g_max,
        remaining_exercises=rem_ex,
    )
