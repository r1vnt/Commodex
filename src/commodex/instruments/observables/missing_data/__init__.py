"""Missing-data detection, classification, strict contractual policies, and analytical imputation (Section 39)."""

from __future__ import annotations

from .backward_fill import apply_backward_fill
from .classification import (
    ClassifiedMissingSlot,
    classify_missing_slot,
    classify_missing_slots,
)
from .coverage_thresholds import (
    CoverageThresholdPolicy,
    CoverageThresholdResult,
    evaluate_coverage_thresholds,
)
from .defer import apply_defer_policy
from .detection import (
    MissingDataDetectionReport,
    MissingGap,
    detect_missing_data,
)
from .diagnostics import MissingDataDiagnostics, build_missing_data_diagnostics
from .error import apply_error_policy
from .fallback import (
    FallbackChain,
    FallbackStep,
    ManualResolutionDecision,
    apply_fallback_chain,
)
from .forward_fill import apply_forward_fill
from .interpolation import InterpolationMethod, apply_interpolation
from .skip import SkipPolicyResult, apply_skip_policy
from .stale_data import StaleDataTreatment, handle_stale_slots
from .substitution import SubstituteValue, apply_estimate, apply_substitution
from .types import (
    ContractualPolicyViolationError,
    DataSlot,
    LookaheadBiasError,
    MissingDataCause,
    MissingDataContext,
    MissingDataError,
    MissingDataStrategy,
    ResolvedDataPoint,
    ValueResolutionCategory,
)
from .validation import (
    MissingDataValidationIssue,
    MissingDataValidationReport,
    validate_missing_data_resolution,
)

__all__ = (
    # Core types, strategies & epistemological categories (Section 39.1 & 39.2)
    "MissingDataStrategy",
    "MissingDataContext",
    "ValueResolutionCategory",
    "MissingDataCause",
    "MissingDataError",
    "LookaheadBiasError",
    "ContractualPolicyViolationError",
    "DataSlot",
    "ResolvedDataPoint",
    # Detection & classification
    "MissingGap",
    "MissingDataDetectionReport",
    "detect_missing_data",
    "ClassifiedMissingSlot",
    "classify_missing_slot",
    "classify_missing_slots",
    # Individual strategies (all 9 Section 39.1 policies)
    "apply_error_policy",
    "apply_defer_policy",
    "SkipPolicyResult",
    "apply_skip_policy",
    "apply_forward_fill",
    "apply_backward_fill",
    "InterpolationMethod",
    "apply_interpolation",
    "SubstituteValue",
    "apply_substitution",
    "apply_estimate",
    # Fallback waterfall, stale handling, coverage thresholds, diagnostics & validation
    "ManualResolutionDecision",
    "FallbackStep",
    "FallbackChain",
    "apply_fallback_chain",
    "StaleDataTreatment",
    "handle_stale_slots",
    "CoverageThresholdPolicy",
    "CoverageThresholdResult",
    "evaluate_coverage_thresholds",
    "MissingDataDiagnostics",
    "build_missing_data_diagnostics",
    "MissingDataValidationIssue",
    "MissingDataValidationReport",
    "validate_missing_data_resolution",
)
