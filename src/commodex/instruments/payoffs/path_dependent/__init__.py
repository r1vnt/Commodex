"""Path-dependent payoff infrastructure (Sections 16 & 31.1)."""

from __future__ import annotations

from .base import (
    PathExtractionResult,
    PathStatisticKind,
    compute_path_statistic,
    extract_numeric_path,
)
from .continuation import PathContinuationResult, continue_path_from_history
from .crossing import (
    CrossingDirection,
    CrossingPayoff,
    CrossingSummary,
    ThresholdCrossingEvent,
    detect_threshold_crossings,
)
from .cumulative import CumulativePathPayoff, CumulativeSumResult, compute_cumulative_sum
from .event_path import EventPathPayoff, EventPathRule
from .extrema import ExtremaKind, PathExtremaResult, RunningExtremaPayoff, compute_running_extrema
from .historical_state import (
    HistoricalPathState,
    build_historical_path_state,
    extend_historical_path_state,
)
from .occupation import OccupationResult, OccupationTimePayoff, compute_occupation
from .partial_path import PartialPathEvaluation, evaluate_partial_path
from .path_requirements import (
    PathCompletenessPolicy,
    PathObservationRequirement,
    PathRequirementCheck,
    check_path_requirements,
)
from .reset import PathResetResult, ResetSegmentResult, ResettingPathPayoff, apply_path_resets
from .rolling_average import RollingAveragePayoff, RollingAverageResult, compute_rolling_average
from .running_average import RunningAveragePayoff, RunningAverageResult, compute_running_average
from .sequence import (
    SequenceMatchResult,
    SequencePathPayoff,
    SequenceStepPredicate,
    evaluate_ordered_sequence,
)
from .statistics import AccumulatedQuantityPayoff, PathStatisticPayoff
from .validation import (
    PathDependentValidationIssue,
    PathDependentValidationReport,
    validate_path_dependent_payoff,
)

__all__ = (
    "PathStatisticKind",
    "PathExtractionResult",
    "extract_numeric_path",
    "compute_path_statistic",
    "PathCompletenessPolicy",
    "PathObservationRequirement",
    "PathRequirementCheck",
    "check_path_requirements",
    "ExtremaKind",
    "PathExtremaResult",
    "compute_running_extrema",
    "RunningExtremaPayoff",
    "CumulativeSumResult",
    "compute_cumulative_sum",
    "CumulativePathPayoff",
    "RunningAverageResult",
    "compute_running_average",
    "RunningAveragePayoff",
    "RollingAverageResult",
    "compute_rolling_average",
    "RollingAveragePayoff",
    "CrossingDirection",
    "ThresholdCrossingEvent",
    "CrossingSummary",
    "detect_threshold_crossings",
    "CrossingPayoff",
    "OccupationResult",
    "compute_occupation",
    "OccupationTimePayoff",
    "SequenceStepPredicate",
    "SequenceMatchResult",
    "evaluate_ordered_sequence",
    "SequencePathPayoff",
    "ResetSegmentResult",
    "PathResetResult",
    "apply_path_resets",
    "ResettingPathPayoff",
    "HistoricalPathState",
    "build_historical_path_state",
    "extend_historical_path_state",
    "PartialPathEvaluation",
    "evaluate_partial_path",
    "PathContinuationResult",
    "continue_path_from_history",
    "PathStatisticPayoff",
    "AccumulatedQuantityPayoff",
    "EventPathRule",
    "EventPathPayoff",
    "PathDependentValidationIssue",
    "PathDependentValidationReport",
    "validate_path_dependent_payoff",
)
