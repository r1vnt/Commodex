"""State-aware commodity swing payoffs (Section 20)."""

from .asymmetric import AsymmetricSwingPayoff
from .base import BaseSwingPayoff, SwingDirection
from .carry_forward import (
    SwingCarryForwardApplication,
    SwingCarryForwardRule,
    apply_swing_carry_forward,
)
from .cumulative_quantity import DynamicFeasibleRange, compute_dynamic_feasible_range
from .daily import DailySwingPayoff
from .daily_constraints import (
    DailyConstraintCheck,
    DailySwingConstraint,
    check_daily_constraint,
    compute_daily_feasible_bounds,
)
from .decision_evaluation import (
    SwingPeriodOutcome,
    SwingPeriodSpec,
    SwingScheduleEvaluation,
    evaluate_swing_decision_step,
    evaluate_swing_schedule,
)
from .deficiency import (
    SwingDeficiencyOutcome,
    SwingDeficiencyRule,
    evaluate_swing_deficiency,
)
from .execution_state import SwingExecutionState
from .exercise_quantity import SwingExerciseStep, extract_swing_schedule
from .global_constraints import (
    GlobalConstraintCheck,
    GlobalSwingConstraint,
    check_global_constraints,
)
from .make_up import (
    SwingMakeUpApplication,
    SwingMakeUpRule,
    apply_swing_make_up,
)
from .multiple_exercise import MultipleExerciseSwingPayoff
from .penalties import (
    SwingPenaltyOutcome,
    SwingPenaltyRule,
    evaluate_swing_penalties,
)
from .periodic import PeriodicSwingPayoff, SettlementGroupSummary
from .symmetric import SymmetricSwingPayoff
from .upward import UpwardSwingPayoff
from .downward import DownwardSwingPayoff
from .validation import (
    SwingValidationIssue,
    SwingValidationReport,
    validate_swing_payoff,
)

__all__ = (
    "SwingExecutionState",
    "DailySwingConstraint",
    "DailyConstraintCheck",
    "compute_daily_feasible_bounds",
    "check_daily_constraint",
    "GlobalSwingConstraint",
    "GlobalConstraintCheck",
    "check_global_constraints",
    "SwingExerciseStep",
    "extract_swing_schedule",
    "DynamicFeasibleRange",
    "compute_dynamic_feasible_range",
    "SwingMakeUpRule",
    "SwingMakeUpApplication",
    "apply_swing_make_up",
    "SwingCarryForwardRule",
    "SwingCarryForwardApplication",
    "apply_swing_carry_forward",
    "SwingDeficiencyRule",
    "SwingDeficiencyOutcome",
    "evaluate_swing_deficiency",
    "SwingPenaltyRule",
    "SwingPenaltyOutcome",
    "evaluate_swing_penalties",
    "SwingPeriodSpec",
    "SwingPeriodOutcome",
    "SwingScheduleEvaluation",
    "evaluate_swing_decision_step",
    "evaluate_swing_schedule",
    "SwingDirection",
    "BaseSwingPayoff",
    "DailySwingPayoff",
    "SettlementGroupSummary",
    "PeriodicSwingPayoff",
    "UpwardSwingPayoff",
    "DownwardSwingPayoff",
    "SymmetricSwingPayoff",
    "AsymmetricSwingPayoff",
    "MultipleExerciseSwingPayoff",
    "SwingValidationIssue",
    "SwingValidationReport",
    "validate_swing_payoff",
)
