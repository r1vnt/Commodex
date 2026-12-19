"""Knowledge-time availability, publication lags, staleness, and point-in-time eligibility (Sections 6 & 36)."""

from __future__ import annotations

from ..history.temporal import (
    KnowledgeTimeSource,
    MissingTimestampPolicy,
    TemporalEligibilityResult,
    TemporalEligibilityStatus,
    filter_by_knowledge_time,
    validate_temporal_eligibility,
)
from .access_status import AccessStatusAssessment, classify_access_status
from .actual_availability import (
    ActualAvailability,
    is_available,
    resolve_actual_availability,
)
from .coverage import AvailabilityCoverageReport, compute_availability_coverage
from .delayed import DelayAssessment, TimelinessStatus, assess_delay, is_overdue
from .eligibility import (
    AvailabilityEligibilityResult,
    evaluate_availability_eligibility,
)
from .expected_availability import (
    ExpectedAvailability,
    get_expected_publication_time,
    is_expected,
)
from .forecast_availability import (
    ForecastAvailabilityAssessment,
    ForecastAvailabilityRecord,
    assess_forecast_availability,
    is_forecast_available_as_of,
)
from .freshness import (
    AgeReferenceBasis,
    FreshnessMeasurement,
    get_observation_age,
    measure_freshness,
)
from .point_in_time import (
    PointInTimeAvailabilityResult,
    evaluate_point_in_time_availability,
    get_available_observations,
    is_available_as_of,
)
from .publication_lag import (
    PublicationLagMeasurement,
    PublicationLagSpec,
    compute_expected_publication_time,
    measure_publication_lag,
)
from .stale import StalenessAssessment, StalenessPolicy, assess_staleness, is_stale
from .types import (
    AccessStatus,
    AvailabilityRecord,
    AvailabilityStatus,
    StalenessContext,
    record_from_observation,
)
from .validation import (
    AvailabilityValidationIssue,
    AvailabilityValidationReport,
    validate_availability,
)

__all__ = (
    # Section 6 temporal exports (preserved)
    "KnowledgeTimeSource",
    "MissingTimestampPolicy",
    "TemporalEligibilityStatus",
    "TemporalEligibilityResult",
    "validate_temporal_eligibility",
    "filter_by_knowledge_time",
    # Core types & enums (Section 36.1)
    "AvailabilityStatus",
    "AccessStatus",
    "StalenessContext",
    "AvailabilityRecord",
    "record_from_observation",
    # Publication lag & expected availability
    "PublicationLagSpec",
    "PublicationLagMeasurement",
    "compute_expected_publication_time",
    "measure_publication_lag",
    "ExpectedAvailability",
    "get_expected_publication_time",
    "is_expected",
    # Actual & point-in-time availability (Section 36.2)
    "ActualAvailability",
    "resolve_actual_availability",
    "is_available",
    "PointInTimeAvailabilityResult",
    "evaluate_point_in_time_availability",
    "is_available_as_of",
    "get_available_observations",
    # Delay, freshness & context-specific staleness
    "TimelinessStatus",
    "DelayAssessment",
    "assess_delay",
    "is_overdue",
    "AgeReferenceBasis",
    "FreshnessMeasurement",
    "measure_freshness",
    "get_observation_age",
    "StalenessPolicy",
    "StalenessAssessment",
    "assess_staleness",
    "is_stale",
    # Access status, eligibility, forecast availability, coverage & validation
    "AccessStatusAssessment",
    "classify_access_status",
    "AvailabilityEligibilityResult",
    "evaluate_availability_eligibility",
    "ForecastAvailabilityRecord",
    "ForecastAvailabilityAssessment",
    "is_forecast_available_as_of",
    "assess_forecast_availability",
    "AvailabilityCoverageReport",
    "compute_availability_coverage",
    "AvailabilityValidationIssue",
    "AvailabilityValidationReport",
    "validate_availability",
)
