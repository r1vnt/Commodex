"""Observable-aware aggregation package wrapping Core Conventions mathematics (Section 31).

Every aggregation validates unit/currency compatibility, weight domains, point-in-time
eligibility, and missing-observation policies, returning a full :class:`AggregationResult`
with coverage, observation versions, preliminary/final status, and provenance.
"""

from __future__ import annotations

from .arithmetic import aggregate_arithmetic_mean
from .base import (
    BaseAggregator,
    PreparedAggregationData,
    build_aggregation_result,
    prepare_aggregation_inputs,
)
from .composite import compose_aggregation_results
from .coverage import compute_aggregation_coverage
from .cumulative import aggregate_cumulative_sum
from .delivery_weighted import aggregate_delivery_hour_weighted_mean
from .extrema import aggregate_maximum, aggregate_minimum
from .geometric import GeometricDomainPolicy, aggregate_geometric_mean
from .grouped import aggregate_by_group
from .median import MedianRule, aggregate_median
from .partial import aggregate_partial_period
from .quantity_weighted import aggregate_quantity_weighted_mean
from .rolling import aggregate_rolling
from .sum import aggregate_sum
from .time_weighted import aggregate_time_weighted_mean
from .types import (
    AggregationCoverage,
    AggregationInput,
    AggregationMethodKind,
    AggregationProvenance,
    AggregationResult,
    ExcludedObservationRecord,
    MissingObservationHandling,
)
from .validation import (
    AggregationValidationIssue,
    AggregationValidationResult,
    validate_aggregation_result,
)
from .volume_weighted import aggregate_volume_weighted_mean
from .weighted import aggregate_weighted_mean

__all__ = (
    # types, coverage & base
    "AggregationMethodKind",
    "MissingObservationHandling",
    "AggregationInput",
    "ExcludedObservationRecord",
    "AggregationCoverage",
    "AggregationProvenance",
    "AggregationResult",
    "compute_aggregation_coverage",
    "BaseAggregator",
    "PreparedAggregationData",
    "prepare_aggregation_inputs",
    "build_aggregation_result",
    # averaging wrappers around Core Conventions
    "aggregate_arithmetic_mean",
    "GeometricDomainPolicy",
    "aggregate_geometric_mean",
    "aggregate_weighted_mean",
    "aggregate_volume_weighted_mean",
    "aggregate_time_weighted_mean",
    "aggregate_quantity_weighted_mean",
    "aggregate_delivery_hour_weighted_mean",
    "MedianRule",
    "aggregate_median",
    # sum, extrema, cumulative, rolling, partial, grouped, composite
    "aggregate_sum",
    "aggregate_minimum",
    "aggregate_maximum",
    "aggregate_cumulative_sum",
    "aggregate_rolling",
    "aggregate_partial_period",
    "aggregate_by_group",
    "compose_aggregation_results",
    # validation
    "AggregationValidationIssue",
    "AggregationValidationResult",
    "validate_aggregation_result",
)
