"""Structured multi-component payoff results infrastructure (Section 33)."""

from __future__ import annotations

from .aggregation import (
    AggregatedComponentSummary,
    IncompatibleAggregationError,
    aggregate_monetary_components,
    aggregate_payoff_results,
    aggregate_quantity_components,
    group_compatible_components,
)
from .base import PayoffResult
from .composite import build_composite_result
from .conditional import ConditionalResultComponent
from .diagnostics import DiagnosticSeverity, PayoffDiagnostic
from .entitlement import EntitlementResultComponent
from .monetary import MonetaryResultComponent
from .partial import build_partial_result
from .physical import PhysicalResultComponent
from .position import PositionResultComponent
from .quantity import QuantityResultComponent
from .scalar import ScalarResultComponent
from .scenario import ScenarioResultEntry, ScenarioResultSet
from .service import ServiceResultComponent
from .types import (
    ConsumedObservationRecord,
    PayoffComponentResult,
    ResultCategory,
    SignConvention,
)
from .unresolved import build_unresolved_result
from .validation import (
    ResultValidationIssue,
    ResultValidationReport,
    validate_payoff_result,
)

__all__ = (
    "DiagnosticSeverity",
    "PayoffDiagnostic",
    "ResultCategory",
    "SignConvention",
    "ConsumedObservationRecord",
    "PayoffComponentResult",
    "PayoffResult",
    "ScalarResultComponent",
    "MonetaryResultComponent",
    "QuantityResultComponent",
    "PhysicalResultComponent",
    "EntitlementResultComponent",
    "PositionResultComponent",
    "ServiceResultComponent",
    "ConditionalResultComponent",
    "build_composite_result",
    "build_partial_result",
    "build_unresolved_result",
    "ScenarioResultEntry",
    "ScenarioResultSet",
    "IncompatibleAggregationError",
    "AggregatedComponentSummary",
    "aggregate_monetary_components",
    "aggregate_quantity_components",
    "group_compatible_components",
    "aggregate_payoff_results",
    "ResultValidationIssue",
    "ResultValidationReport",
    "validate_payoff_result",
)
