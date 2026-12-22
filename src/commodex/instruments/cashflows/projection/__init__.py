"""Non-stochastic future cashflow projections separated strictly from determined obligations."""

from __future__ import annotations

from .assumptions import ProjectionAssumptions, ScenarioDefinition
from .conditional import condition_key_for, project_conditional, resolve_condition
from .deterministic import project_deterministic, project_from_inputs
from .engine import CashFlowProjectionEngine, CashFlowProjector, build_future_swap_spec
from .enums import ProjectionMethod, ProjectionMissingDataPolicy
from .models import (
    FutureCashFlowSpec,
    ProjectedCashFlowItem,
    ProjectionResult,
    ScenarioProjectionResult,
    ScenarioProjectionSet,
    is_determined_obligation,
    partition_determined_vs_projected,
)
from .partial import PartialProgress, partial_progress, project_partial
from .scenario import (
    ScenarioComparison,
    ScenarioRange,
    compare_scenarios,
    project_scenario_based,
    scenario_assumptions,
    scenario_range,
)
from .support import SpecContext, resolve_numeric_inputs
from .unresolved import MissingInput, handle_missing_inputs, missing_inputs_report, project_symbolic

__all__ = (
    # enums
    "ProjectionMethod",
    "ProjectionMissingDataPolicy",
    # assumptions
    "ProjectionAssumptions",
    "ScenarioDefinition",
    # models & guards
    "FutureCashFlowSpec",
    "ProjectedCashFlowItem",
    "ProjectionResult",
    "ScenarioProjectionResult",
    "ScenarioProjectionSet",
    "is_determined_obligation",
    "partition_determined_vs_projected",
    # engine & helpers
    "CashFlowProjector",
    "CashFlowProjectionEngine",
    "build_future_swap_spec",
    # per-method projectors
    "SpecContext",
    "resolve_numeric_inputs",
    "project_deterministic",
    "project_from_inputs",
    "project_conditional",
    "resolve_condition",
    "condition_key_for",
    "project_partial",
    "project_scenario_based",
    "project_symbolic",
    "handle_missing_inputs",
    # partial progress
    "PartialProgress",
    "partial_progress",
    # scenario comparison
    "scenario_assumptions",
    "ScenarioComparison",
    "compare_scenarios",
    "ScenarioRange",
    "scenario_range",
    # missing-data reporting
    "MissingInput",
    "missing_inputs_report",
)
