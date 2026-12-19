"""Temporal history, revision chains, vintages, and point-in-time historical views (Sections 6 & 41.1)."""

from __future__ import annotations

from .comparison import (
    HistoricalPointDifference,
    HistoricalSeriesComparison,
    compare_historical_series,
)
from .filtering import filter_historical_observations
from .historical_query import HistoricalQuerySpec, execute_historical_query
from .point_in_time import get_first_available_series, get_series_as_of
from .reconciliation import HistoricalReconciliationReport, reconcile_historical_series
from .revisions import get_revision_history
from .series import HistoricalSeriesView, get_series_history
from .temporal import (
    KnowledgeTimeSource,
    MissingTimestampPolicy,
    ObservationTimestamps,
    PointInTimeResolutionResult,
    TemporalEligibilityResult,
    TemporalEligibilityStatus,
    TimeDimension,
    extract_timestamps,
    filter_by_knowledge_time,
    filter_by_observation_time,
    filter_by_publication_time,
    get_final_observation,
    get_first_published_observation,
    get_latest_available_observation,
    get_observation_as_of,
    get_observation_history,
    get_observation_revision,
    validate_temporal_eligibility,
)
from .types import HistoricalObservation, VintageSnapshot
from .validation import (
    HistoryValidationIssue,
    HistoryValidationReport,
    validate_historical_series,
)
from .versions import get_series_by_version, list_available_versions
from .vintage import build_vintage_snapshot, get_available_vintages

__all__ = (
    # Section 6 temporal exports (preserved)
    "TimeDimension",
    "KnowledgeTimeSource",
    "MissingTimestampPolicy",
    "TemporalEligibilityStatus",
    "ObservationTimestamps",
    "TemporalEligibilityResult",
    "PointInTimeResolutionResult",
    "extract_timestamps",
    "get_observation_as_of",
    "get_first_published_observation",
    "get_latest_available_observation",
    "get_final_observation",
    "get_observation_revision",
    "get_observation_history",
    "validate_temporal_eligibility",
    "filter_by_observation_time",
    "filter_by_publication_time",
    "filter_by_knowledge_time",
    # Section 41.1 historical views & queries
    "HistoricalObservation",
    "VintageSnapshot",
    "HistoricalSeriesView",
    "get_series_history",
    "list_available_versions",
    "get_series_by_version",
    "get_revision_history",
    "get_series_as_of",
    "get_first_available_series",
    "get_available_vintages",
    "build_vintage_snapshot",
    "HistoricalQuerySpec",
    "execute_historical_query",
    "HistoricalPointDifference",
    "HistoricalSeriesComparison",
    "compare_historical_series",
    "filter_historical_observations",
    "HistoricalReconciliationReport",
    "reconcile_historical_series",
    "HistoryValidationIssue",
    "HistoryValidationReport",
    "validate_historical_series",
)
