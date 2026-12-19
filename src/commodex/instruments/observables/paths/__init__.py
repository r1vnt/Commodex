"""Observation paths package (Section 34).

Provides immutable realised, partial realised, forecast, scenario, simulated,
multi-underlying, and segmented observation paths together with path statistics
(extrema, cumulative sums, threshold crossings, occupation time) and epistemologically
strict continuous vs discrete barrier monitoring.
"""

from __future__ import annotations

from .barrier_monitoring import (
    BarrierDirection,
    BarrierMonitoringResult,
    evaluate_barrier_monitoring,
)
from .base import BaseObservationPath, ObservationPathRegistry
from .numerical import (
    BINARY64_PARITY_TOLERANCE,
    ColumnarObservationSeries,
    NumericPath,
)
from .continuity import PathContinuityReport, PathGap, assess_path_continuity
from .coverage import PathCoverageReport, compute_path_coverage
from .cumulative import (
    PathCumulativePoint,
    PathCumulativeResult,
    compute_path_cumulative,
)
from .extrema import PathExtremaResult, compute_path_extrema
from .multi_underlying import (
    MultiUnderlyingPath,
    MultiUnderlyingSlice,
    align_multi_underlying_paths,
)
from .observation_windows import slice_path_to_window
from .occupation_time import OccupationTimeResult, compute_occupation_time
from .partial_path import combine_partial_with_projection, create_partial_realised_path
from .path_segments import (
    PathSegment,
    SegmentedObservationPath,
    build_segmented_path,
)
from .projected_path import create_projected_path
from .realised_path import create_realised_path
from .scenario_path import create_scenario_path, create_simulated_path
from .threshold_crossing import (
    ThresholdCrossingEvent,
    ThresholdCrossingSummary,
    detect_threshold_crossings,
)
from .types import (
    BarrierMonitoringOutcome,
    ObservationPath,
    PathCategory,
    PathPoint,
    PathSamplingDensity,
)
from .validation import (
    PathValidationIssue,
    PathValidationResult,
    validate_barrier_result_for_settlement,
    validate_path_for_realised_settlement,
)

__all__ = (
    "BINARY64_PARITY_TOLERANCE",
    "ColumnarObservationSeries",
    "NumericPath",
    # core types & base
    "PathCategory",
    "PathSamplingDensity",
    "BarrierMonitoringOutcome",
    "PathPoint",
    "ObservationPath",
    "BaseObservationPath",
    "ObservationPathRegistry",
    # path constructors
    "create_realised_path",
    "create_partial_realised_path",
    "combine_partial_with_projection",
    "create_projected_path",
    "create_scenario_path",
    "create_simulated_path",
    "MultiUnderlyingSlice",
    "MultiUnderlyingPath",
    "align_multi_underlying_paths",
    "slice_path_to_window",
    "PathSegment",
    "SegmentedObservationPath",
    "build_segmented_path",
    # continuity, coverage & statistics
    "PathGap",
    "PathContinuityReport",
    "assess_path_continuity",
    "PathCoverageReport",
    "compute_path_coverage",
    "PathExtremaResult",
    "compute_path_extrema",
    "PathCumulativePoint",
    "PathCumulativeResult",
    "compute_path_cumulative",
    "ThresholdCrossingEvent",
    "ThresholdCrossingSummary",
    "detect_threshold_crossings",
    "BarrierDirection",
    "BarrierMonitoringResult",
    "evaluate_barrier_monitoring",
    "OccupationTimeResult",
    "compute_occupation_time",
    # validation
    "PathValidationIssue",
    "PathValidationResult",
    "validate_path_for_realised_settlement",
    "validate_barrier_result_for_settlement",
)
