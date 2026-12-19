"""Averaging and Asian commodity payoffs powered by observables/fixings and observables/aggregation (Section 9)."""

from __future__ import annotations

from .arithmetic import compute_arithmetic_average
from .asian_call import (
    AsianAverageStrikeCallPayoff,
    AsianCallPayoff,
    evaluate_asian_call_payoff,
)
from .asian_put import (
    AsianAverageStrikePutPayoff,
    AsianPutPayoff,
    evaluate_asian_put_payoff,
)
from .average_price import AveragePricePayoff
from .average_spread import AverageSpreadPayoff
from .average_strike import AverageStrikePayoff
from .base import (
    AverageEvaluationResult,
    AveragingMethod,
    BaseAveragingPayoff,
    coerce_aggregation_inputs,
    fixing_series_to_aggregation_inputs,
    resolve_averaging_source,
)
from .continuous import (
    ContinuousIntegrationRule,
    ContinuousSamplePoint,
    evaluate_continuous_average,
)
from .delivery_weighted import compute_delivery_weighted_average
from .discrete import DiscreteAveragingSpec, evaluate_discrete_average
from .geometric import GeometricDomainPolicy, compute_geometric_average
from .harmonic import compute_harmonic_average
from .median import MedianRule, compute_median_average
from .multiple_windows import AveragingWindowSpec, MultipleWindowsAveragingPayoff
from .outstanding_component import OutstandingAverageComponent, extract_outstanding_component
from .partial_fixing import (
    PartialAverageDecomposition,
    decompose_partial_average,
    project_partial_average,
)
from .quantity_weighted import compute_quantity_weighted_average
from .realised_component import (
    FixingFinalityRecord,
    RealisedAverageComponent,
    extract_realised_component,
)
from .time_weighted import compute_time_weighted_average
from .trimmed import TrimmedRule, compute_trimmed_average
from .validation import (
    AveragingValidationIssue,
    AveragingValidationReport,
    validate_averaging_payoff,
)
from .volume_weighted import compute_volume_weighted_average
from .weighted import compute_weighted_average

__all__ = (
    # Base & adapters
    "AveragingMethod",
    "AverageEvaluationResult",
    "BaseAveragingPayoff",
    "fixing_series_to_aggregation_inputs",
    "coerce_aggregation_inputs",
    "resolve_averaging_source",
    # All 10 averaging methodologies (Section 9.3)
    "compute_arithmetic_average",
    "GeometricDomainPolicy",
    "compute_geometric_average",
    "compute_weighted_average",
    "compute_volume_weighted_average",
    "compute_quantity_weighted_average",
    "compute_time_weighted_average",
    "compute_delivery_weighted_average",
    "compute_harmonic_average",
    "MedianRule",
    "compute_median_average",
    "TrimmedRule",
    "compute_trimmed_average",
    # Discrete, continuous & multiple windows
    "DiscreteAveragingSpec",
    "evaluate_discrete_average",
    "ContinuousIntegrationRule",
    "ContinuousSamplePoint",
    "evaluate_continuous_average",
    "AveragingWindowSpec",
    "MultipleWindowsAveragingPayoff",
    # Partial fixing decomposition (Section 9.4)
    "FixingFinalityRecord",
    "RealisedAverageComponent",
    "extract_realised_component",
    "OutstandingAverageComponent",
    "extract_outstanding_component",
    "PartialAverageDecomposition",
    "decompose_partial_average",
    "project_partial_average",
    # Asian payoffs (Section 9.2)
    "AveragePricePayoff",
    "AverageStrikePayoff",
    "AsianCallPayoff",
    "AsianAverageStrikeCallPayoff",
    "evaluate_asian_call_payoff",
    "AsianPutPayoff",
    "AsianAverageStrikePutPayoff",
    "evaluate_asian_put_payoff",
    "AverageSpreadPayoff",
    # Validation
    "AveragingValidationIssue",
    "AveragingValidationReport",
    "validate_averaging_payoff",
)
