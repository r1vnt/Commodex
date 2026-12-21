"""Non-stochastic future cashflow projections separated strictly from determined obligations."""

from __future__ import annotations

from .assumptions import ProjectionAssumptions, ScenarioDefinition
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
)
