"""Barrier commodity payoffs: single, double, window, step, Parisian, soft, multi-asset & rebates (Section 11)."""

from __future__ import annotations

from .base import BaseBarrierPayoff
from .continuous import evaluate_continuous_barrier
from .cumulative_parisian import CumulativeParisianBarrierPayoff
from .discrete import (
    BarrierObservation,
    coerce_barrier_observations,
    evaluate_discrete_barrier,
    is_monitoring_complete,
)
from .double_barrier import DoubleBarrierPayoff
from .down_and_in import DownAndInPayoff
from .down_and_out import DownAndOutPayoff
from .knock_in import KnockInBarrierPayoff
from .knock_out import KnockOutBarrierPayoff
from .multi_asset import (
    BarrierTriggerRule,
    MultiAssetBarrierCombinator,
    MultiAssetBarrierPayoff,
)
from .parisian import ParisianBarrierPayoff
from .rebates import RebateOutcome, RebateSpec, RebateTiming, resolve_rebate
from .soft_barrier import SoftBarrierPayoff
from .step_barrier import BarrierStep, StepBarrierPayoff
from .trigger_state import (
    BarrierAction,
    BarrierDirection,
    BarrierTriggerState,
    BarrierTriggerStatus,
    ExternalBarrierEvent,
    is_barrier_crossed,
    resolve_prior_or_external_trigger,
)
from .up_and_in import UpAndInPayoff
from .up_and_out import UpAndOutPayoff
from .validation import BarrierValidationIssue, BarrierValidationReport, validate_barrier_payoff
from .window_barrier import WindowBarrierPayoff

__all__ = (
    # Trigger state, events & rebates
    "BarrierTriggerStatus",
    "BarrierAction",
    "BarrierDirection",
    "ExternalBarrierEvent",
    "BarrierTriggerState",
    "is_barrier_crossed",
    "resolve_prior_or_external_trigger",
    "RebateTiming",
    "RebateSpec",
    "RebateOutcome",
    "resolve_rebate",
    # Discrete & continuous monitoring
    "BarrierObservation",
    "coerce_barrier_observations",
    "is_monitoring_complete",
    "evaluate_discrete_barrier",
    "evaluate_continuous_barrier",
    # Base & single-barrier structures
    "BaseBarrierPayoff",
    "KnockInBarrierPayoff",
    "KnockOutBarrierPayoff",
    "UpAndInPayoff",
    "UpAndOutPayoff",
    "DownAndInPayoff",
    "DownAndOutPayoff",
    # Advanced barrier structures
    "DoubleBarrierPayoff",
    "WindowBarrierPayoff",
    "BarrierStep",
    "StepBarrierPayoff",
    "ParisianBarrierPayoff",
    "CumulativeParisianBarrierPayoff",
    "SoftBarrierPayoff",
    "MultiAssetBarrierCombinator",
    "BarrierTriggerRule",
    "MultiAssetBarrierPayoff",
    # Validation
    "BarrierValidationIssue",
    "BarrierValidationReport",
    "validate_barrier_payoff",
)
