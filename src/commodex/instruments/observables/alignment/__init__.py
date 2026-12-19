"""Multi-series observation alignment, synchronisation, and point-in-time cutoff enforcement (Section 38)."""

from __future__ import annotations

from .asof import align_as_of
from .calendar_alignment import align_by_reference_date
from .delivery_alignment import DeliveryPeriodKey, align_by_delivery_period
from .exact import align_exact
from .frequency_alignment import (
    FrequencyAlignedBucket,
    FrequencyAggregationMode,
    align_frequency,
)
from .interval_overlap import align_by_interval_overlap
from .multi_series import (
    AlignedMultiSeriesRow,
    MultiSeriesAlignmentResult,
    align_by_timestamp,
    align_observations,
    align_series,
    get_alignment_diagnostics,
    get_unmatched_observations,
)
from .nearest import align_nearest
from .next import align_next
from .previous import align_previous
from .session_alignment import TradingSessionWindow, align_by_session
from .synchronisation import SynchronisationCheckResult, check_series_synchronisation
from .timezone_alignment import TimezoneAlignedObservation, align_timezone
from .tolerance import TimestampTolerance, is_within_tolerance
from .types import (
    AlignableObservation,
    AlignmentDiagnostics,
    AlignmentMatch,
    AlignmentMethod,
    AlignmentResult,
    AlignmentStatus,
)
from .validation import (
    AlignmentValidationIssue,
    AlignmentValidationReport,
    validate_alignment,
)

__all__ = (
    # Core types (Section 38.1)
    "AlignmentMethod",
    "AlignmentStatus",
    "AlignableObservation",
    "AlignmentMatch",
    "AlignmentDiagnostics",
    "AlignmentResult",
    # Tolerance & single-series matchers
    "TimestampTolerance",
    "is_within_tolerance",
    "align_exact",
    "align_as_of",
    "align_previous",
    "align_next",
    "align_nearest",
    # Calendar, session, delivery, timezone, frequency, interval overlap
    "align_by_reference_date",
    "TradingSessionWindow",
    "align_by_session",
    "DeliveryPeriodKey",
    "align_by_delivery_period",
    "TimezoneAlignedObservation",
    "align_timezone",
    "FrequencyAggregationMode",
    "FrequencyAlignedBucket",
    "align_frequency",
    "align_by_interval_overlap",
    # Multi-series, synchronisation, diagnostics & validation (Section 38.3)
    "SynchronisationCheckResult",
    "check_series_synchronisation",
    "AlignedMultiSeriesRow",
    "MultiSeriesAlignmentResult",
    "align_by_timestamp",
    "align_observations",
    "align_series",
    "get_unmatched_observations",
    "get_alignment_diagnostics",
    "AlignmentValidationIssue",
    "AlignmentValidationReport",
    "validate_alignment",
)
