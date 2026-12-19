"""Commodity spread observables package (Section 11).

Supports both directly observed market spreads and leg-derived spreads governed by
Core spread quotation conventions, with independent leg timestamps, timing-mismatch
synchronisation checks, Core Units normalisation, explicit FX conversion, leg ratios,
location/grade adjustments, and full provenance.
"""

from __future__ import annotations

from .basis import create_observed_basis_spread, derive_basis_spread
from .calendar import create_observed_calendar_spread, derive_calendar_spread
from .clean_dark import create_observed_clean_dark_spread, derive_clean_dark_spread
from .clean_spark import create_observed_clean_spark_spread, derive_clean_spark_spread
from .crack import create_observed_crack_spread, derive_crack_spread
from .crush import create_observed_crush_spread, derive_crush_spread
from .dark import create_observed_dark_spread, derive_dark_spread
from .derived import (
    check_leg_synchronisation,
    compute_leg_timing_mismatch,
    derive_simple_spread,
    derive_spread_from_convention,
    normalise_leg_price,
)
from .freight import create_observed_freight_spread, derive_freight_spread
from .intercommodity import create_observed_intercommodity_spread, derive_intercommodity_spread
from .location import create_observed_location_spread, derive_location_spread
from .observed import create_observed_spread, ensure_directly_observed_spread
from .processing import create_observed_processing_spread, derive_processing_spread
from .quality import create_observed_quality_spread, derive_quality_spread
from .ratios import SpreadLegRatio, compute_price_ratio, ratio_summary_from_convention
from .spark import create_observed_spark_spread, derive_spark_spread
from .types import (
    SpreadAdjustment,
    SpreadCategory,
    SpreadLegObservation,
    SpreadObservation,
    SpreadOriginKind,
    SpreadProvenance,
    SpreadQuotationMode,
    SpreadType,
    TimingSynchronisationPolicy,
)
from .validation import (
    SpreadValidationIssue,
    SpreadValidationResult,
    compare_observed_and_derived_spread,
    validate_leg_synchronisation,
    validate_spread_observation,
)

__all__ = (
    # Core types & enums
    "SpreadType",
    "SpreadQuotationMode",
    "SpreadCategory",
    "SpreadOriginKind",
    "TimingSynchronisationPolicy",
    "SpreadAdjustment",
    "SpreadLegObservation",
    "SpreadProvenance",
    "SpreadObservation",
    "SpreadLegRatio",
    "SpreadValidationIssue",
    "SpreadValidationResult",
    # Observed & derived core
    "create_observed_spread",
    "ensure_directly_observed_spread",
    "compute_leg_timing_mismatch",
    "check_leg_synchronisation",
    "normalise_leg_price",
    "derive_simple_spread",
    "derive_spread_from_convention",
    "ratio_summary_from_convention",
    "compute_price_ratio",
    # Spread family helpers
    "create_observed_calendar_spread",
    "derive_calendar_spread",
    "create_observed_location_spread",
    "derive_location_spread",
    "create_observed_basis_spread",
    "derive_basis_spread",
    "create_observed_quality_spread",
    "derive_quality_spread",
    "create_observed_intercommodity_spread",
    "derive_intercommodity_spread",
    "create_observed_crack_spread",
    "derive_crack_spread",
    "create_observed_spark_spread",
    "derive_spark_spread",
    "create_observed_dark_spread",
    "derive_dark_spread",
    "create_observed_clean_spark_spread",
    "derive_clean_spark_spread",
    "create_observed_clean_dark_spread",
    "derive_clean_dark_spread",
    "create_observed_crush_spread",
    "derive_crush_spread",
    "create_observed_freight_spread",
    "derive_freight_spread",
    "create_observed_processing_spread",
    "derive_processing_spread",
    # Validation & reconciliation
    "validate_leg_synchronisation",
    "validate_spread_observation",
    "compare_observed_and_derived_spread",
)
