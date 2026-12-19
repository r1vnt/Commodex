"""Commodity and battery storage payoffs — inventory balance, ratchets, cycling, fees, and dispatch evaluation (Section 21)."""

from .base import BaseStoragePayoff, StorageAssetClass, StorageContractMode
from .battery_dispatch import BatteryDispatchPayoff
from .cycling import CyclingCheckResult, CyclingConstraintSpec, check_cycling_constraints
from .decision_evaluation import (
    StorageDispatchDecision,
    StoragePeriodOutcome,
    StoragePeriodSpec,
    StorageScheduleEvaluation,
    evaluate_storage_schedule,
    extract_storage_dispatch,
)
from .efficiency import StorageEfficiencySpec
from .fixed_capacity_fee import FixedCapacityFeeSpec, compute_fixed_capacity_fee
from .fuel_use import FuelUseMode, FuelUseOutcome, FuelUseSpec, compute_fuel_use
from .injection import InjectionCheckResult, InjectionConstraintSpec, check_injection_feasibility
from .injection_fee import InjectionFeeSpec, compute_injection_fee
from .inventory import StorageInventoryState
from .inventory_balance import InventoryStepResult, step_inventory_balance
from .losses import StandingLossSpec, compute_standing_loss
from .penalties import StoragePenaltySpec, evaluate_storage_penalties
from .ratchets import InventoryRatchetBand, StorageRatchetSchedule
from .storage_margin import StorageMarginPayoff
from .terminal_inventory import (
    TerminalInventoryOutcome,
    TerminalInventorySpec,
    TerminalInventoryTreatment,
    evaluate_terminal_inventory,
)
from .throughput_fee import ThroughputFeeBasis, ThroughputFeeSpec, compute_throughput_fee
from .validation import (
    StorageValidationIssue,
    StorageValidationReport,
    validate_storage_payoff,
)
from .withdrawal import WithdrawalCheckResult, WithdrawalConstraintSpec, check_withdrawal_feasibility
from .withdrawal_fee import WithdrawalFeeSpec, compute_withdrawal_fee

__all__ = (
    "StorageEfficiencySpec",
    "FuelUseMode",
    "FuelUseSpec",
    "FuelUseOutcome",
    "compute_fuel_use",
    "StandingLossSpec",
    "compute_standing_loss",
    "StorageInventoryState",
    "InventoryStepResult",
    "step_inventory_balance",
    "InjectionConstraintSpec",
    "InjectionCheckResult",
    "check_injection_feasibility",
    "WithdrawalConstraintSpec",
    "WithdrawalCheckResult",
    "check_withdrawal_feasibility",
    "InventoryRatchetBand",
    "StorageRatchetSchedule",
    "CyclingConstraintSpec",
    "CyclingCheckResult",
    "check_cycling_constraints",
    "FixedCapacityFeeSpec",
    "compute_fixed_capacity_fee",
    "InjectionFeeSpec",
    "compute_injection_fee",
    "WithdrawalFeeSpec",
    "compute_withdrawal_fee",
    "ThroughputFeeBasis",
    "ThroughputFeeSpec",
    "compute_throughput_fee",
    "TerminalInventoryTreatment",
    "TerminalInventorySpec",
    "TerminalInventoryOutcome",
    "evaluate_terminal_inventory",
    "StoragePenaltySpec",
    "evaluate_storage_penalties",
    "StorageDispatchDecision",
    "StoragePeriodSpec",
    "StoragePeriodOutcome",
    "StorageScheduleEvaluation",
    "extract_storage_dispatch",
    "evaluate_storage_schedule",
    "StorageAssetClass",
    "StorageContractMode",
    "BaseStoragePayoff",
    "StorageMarginPayoff",
    "BatteryDispatchPayoff",
    "StorageValidationIssue",
    "StorageValidationReport",
    "validate_storage_payoff",
)
