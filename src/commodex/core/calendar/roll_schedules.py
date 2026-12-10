"""Public rolling facade: plans, targets and transfer instructions, never executions."""
from .rolling.enums import *
from .rolling.types import (WeightProfileSpec, ObservationSettings, RollMarketObservation, RollTriggerSpec,
    ContractSelectionSpec, ContractTieBreakPolicy, RollConstraint, RollWindowSpec, RollStrategySpec,
    RollContract, ContractEligibilityResult, ConstraintResult, TriggerResult, ContractWeight,
    ExposureTransfer, RollAllocationResult, ContractExposureSpec, RollStep, RollSchedule, RollFill, RollExecutionSchedule)
from .rolling.exceptions import *
from .rolling.registry import (RollStrategyRegistry, RollRegistrySnapshot, RollExtensionRegistry,
    register_roll_strategy, get_roll_strategy, list_roll_strategies, get_roll_schedule_as_of, reconstruct_roll_schedule)
from .rolling.eligibility import (is_roll_eligible, validate_roll_eligibility, get_eligible_roll_contracts,
    get_ineligible_roll_contracts, filter_contracts_by_maturity, filter_contracts_by_notice,
    filter_contracts_by_delivery, filter_contracts_by_liquidity, filter_contracts_by_trading_availability,
    get_contract_eligibility_score, get_eligibility_failures, explain_contract_eligibility)
from .rolling.contract_selection import (select_roll_contract, select_roll_contracts,
    rank_contracts_by_volume, rank_contracts_by_open_interest)
from .rolling.triggers import (evaluate_roll_trigger, calculate_volume_ratio, calculate_volume_share,
    detect_volume_crossover, detect_persistent_volume_crossover, calculate_rolling_average_volume,
    calculate_volume_migration, validate_volume_observations, calculate_open_interest_ratio,
    calculate_open_interest_share, detect_open_interest_crossover, detect_persistent_open_interest_crossover,
    calculate_open_interest_migration, calculate_open_interest_change)
from .rolling.deadlines import get_roll_deadline, get_roll_constraints, RollDeadline
from .rolling.roll_windows import generate_roll_window, validate_roll_window, RollWindow
from .rolling.roll_weights import (generate_roll_weights, generate_linear_weights, generate_front_loaded_weights,
    generate_back_loaded_weights, generate_exponential_weights, generate_logistic_weights,
    generate_cosine_weights, generate_smoothstep_weights, generate_smootherstep_weights,
    generate_custom_weights, generate_liquidity_weights, generate_adaptive_weights, normalise_weights,
    validate_weights, calculate_incremental_weights, calculate_cumulative_weights, interpolate_weights,
    resample_weight_profile, redistribute_weights, calculate_remaining_weights, compare_weight_profiles)
from .rolling.multi_contract import (calculate_roll_transfers, calculate_transfer_matrix, validate_transfer_matrix,
    allocate_multiple_targets, allocate_multiple_sources, validate_exposure_conservation,
    net_simultaneous_transfers, resolve_overlapping_rolls, calculate_residual_allocations, aggregate_roll_schedules)
from .rolling.roll_generation import generate_roll_schedule, generate_weighted_roll_schedule, generate_multi_contract_roll
from .rolling.strategies.constant_maturity import (get_maturity_bracketing_contracts, calculate_constant_maturity_weights,
    generate_constant_maturity_schedule, calculate_weighted_average_maturity, validate_target_maturity, get_constant_maturity_deviation)
from .rolling.strategies.liquidity_based import calculate_liquidity_scores, apply_liquidity_hysteresis
from .rolling.exposure_mapping import map_roll_exposure
from .rolling.multi_leg import generate_multi_leg_roll, MultiLegRollPlan
from .rolling.roll_states import (get_roll_state, get_roll_progress, get_completed_steps, get_remaining_steps,
    get_remaining_target_exposure, get_remaining_roll_exposure, get_next_roll_step, pause_roll, resume_roll,
    revise_roll_schedule, cancel_roll_schedule, reconstruct_roll_state)
from .rolling.validation import validate_roll_schedule, explain_roll_schedule
from .rolling.coverage import get_roll_coverage
from .rolling.observations.providers import (InMemoryObservationProvider, CSVObservationProvider,
    SyntheticObservationProvider, ObservationView, observation_available_at, is_observation_available)
from .rolling.policies import roll_strategy_from_mapping, roll_strategy_from_json
from .rolling.contract_universe import ContractCycleUniverse
from .rolling.batch import generate_roll_schedules_batch, validate_roll_schedules_batch, get_roll_states_batch
from .rolling.overrides import RollOverride,apply_roll_override,revise_interrupted_roll
from .rolling.historical import list_roll_revisions,compare_roll_revisions
from .rolling.strategies.index_based import (IndexRollMethodology,IndexMethodologyRegistry,
    validate_index_methodology,build_index_roll_strategy)

validate_roll_weights = validate_weights
