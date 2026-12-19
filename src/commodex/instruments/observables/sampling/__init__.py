"""Observation sampling package (Section 29).

Provides deterministic, lineage-preserving sampling methodologies (exact point, first,
last, minimum, maximum, mean, sum, OHLC, weighted, interval overlap), bucket assignment,
DST-aware timezone alignment, resampling, and official-label integrity guards.
"""

from __future__ import annotations

from .bucket_assignment import (
    AssignedBucket,
    BucketAssignmentResult,
    assign_samples_to_buckets,
)
from .first import sample_first
from .interval import IntervalOverlapEntry, sample_interval_overlap
from .last import sample_last
from .maximum import sample_maximum
from .mean import sample_mean
from .minimum import sample_minimum
from .ohlc import SampledOHLC, sample_ohlc
from .point import sample_exact_point
from .resampling import ResampledSeriesResult, resample_samples
from .sampling_windows import (
    SamplingWindowSpec,
    apply_duplicate_policy,
    contains_timestamp,
    select_window_samples,
)
from .sum import sample_sum
from .timezone_alignment import (
    align_timestamp_to_timezone,
    build_local_day_window,
    group_samples_by_local_date,
)
from .types import (
    BucketLabelSide,
    DuplicateTimestampPolicy,
    EmptyWindowPolicy,
    IntervalBoundaryMode,
    PartialIntervalPolicy,
    SampledObservation,
    SampleInput,
    SamplingLineage,
    SamplingMethodKind,
)
from .validation import (
    SamplingValidationIssue,
    SamplingValidationResult,
    validate_official_exchange_close_claim,
    validate_sampled_observation,
)
from .weighted import sample_weighted

__all__ = (
    # types & policies
    "SamplingMethodKind",
    "IntervalBoundaryMode",
    "DuplicateTimestampPolicy",
    "EmptyWindowPolicy",
    "PartialIntervalPolicy",
    "BucketLabelSide",
    "SampleInput",
    "SamplingLineage",
    "SampledObservation",
    # windows & helpers
    "SamplingWindowSpec",
    "contains_timestamp",
    "apply_duplicate_policy",
    "select_window_samples",
    # sampling methods
    "sample_exact_point",
    "sample_first",
    "sample_last",
    "sample_minimum",
    "sample_maximum",
    "sample_mean",
    "sample_sum",
    "SampledOHLC",
    "sample_ohlc",
    "sample_weighted",
    "IntervalOverlapEntry",
    "sample_interval_overlap",
    # buckets, timezone alignment, resampling
    "AssignedBucket",
    "BucketAssignmentResult",
    "assign_samples_to_buckets",
    "align_timestamp_to_timezone",
    "build_local_day_window",
    "group_samples_by_local_date",
    "ResampledSeriesResult",
    "resample_samples",
    # validation
    "SamplingValidationIssue",
    "SamplingValidationResult",
    "validate_sampled_observation",
    "validate_official_exchange_close_claim",
)
