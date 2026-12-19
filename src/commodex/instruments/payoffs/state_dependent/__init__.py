"""State-dependent payoff and state-transition infrastructure (Sections 16 & 31)."""

from __future__ import annotations

from .accumulation import AccumulationTransitionModel
from .base import BaseStateDependentPayoff, StateOrigin, extract_payoff_state
from .contractual_state import ContractualStatePayoff
from .depletion import DepletionTransitionModel
from .exercise_history import ExerciseHistoryState, ExerciseRecord, record_exercise
from .exercise_state import PriorExerciseDependentPayoff
from .inventory import InventoryDependentPayoff, InventoryTierRule
from .inventory_state import InventoryState, apply_inventory_step
from .replay import StateReplayResult, replay_state_transitions
from .state import (
    PayoffStateRecord,
    branch_hypothetical_state_record,
    derive_realised_state_record,
)
from .state_variables import StateVariableKind, StateVariableSchema, StateVariableSpec
from .target_state import TargetRedemptionState, apply_target_step
from .termination_state import TerminationReason, TerminationState, trigger_termination
from .transitions import (
    CallableStateTransition,
    StateTransitionProtocol,
    StepInput,
    StepTransitionOutcome,
)
from .validation import (
    StateDependentValidationIssue,
    StateDependentValidationReport,
    validate_state_dependent_payoff,
    validate_state_record,
)

__all__ = (
    "StateOrigin",
    "extract_payoff_state",
    "BaseStateDependentPayoff",
    "PayoffStateRecord",
    "derive_realised_state_record",
    "branch_hypothetical_state_record",
    "StateVariableKind",
    "StateVariableSpec",
    "StateVariableSchema",
    "StepInput",
    "StepTransitionOutcome",
    "StateTransitionProtocol",
    "CallableStateTransition",
    "AccumulationTransitionModel",
    "DepletionTransitionModel",
    "ExerciseRecord",
    "ExerciseHistoryState",
    "record_exercise",
    "InventoryState",
    "apply_inventory_step",
    "TargetRedemptionState",
    "apply_target_step",
    "TerminationReason",
    "TerminationState",
    "trigger_termination",
    "StateReplayResult",
    "replay_state_transitions",
    "InventoryTierRule",
    "InventoryDependentPayoff",
    "PriorExerciseDependentPayoff",
    "ContractualStatePayoff",
    "StateDependentValidationIssue",
    "StateDependentValidationReport",
    "validate_state_dependent_payoff",
    "validate_state_record",
)
