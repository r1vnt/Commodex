"""Commodity return transformation observables package (Section 15).

Supports simple, logarithmic, absolute price-difference, percentage-change, excess,
total, cumulative, rolling, annualised, and explicitly normalised returns while
protecting against misleading negative-denominator calculations and never silently
shifting non-positive commodity prices.
"""

from __future__ import annotations

from .annualisation import (
    AnnualisationBasis,
    annualise_log_return,
    annualise_price_difference,
    annualise_simple_return,
)
from .cumulative import compute_cumulative_return, compute_cumulative_series
from .excess_return import (
    ExcessReturnMethodology,
    compute_excess_return,
    compute_futures_roll_excess_return,
)
from .logarithmic import compute_log_return, compute_log_return_series
from .missing_periods import compute_scheduled_returns, detect_missing_dates
from .normalised import compute_normalised_return
from .percentage_change import (
    compute_percentage_change,
    decimal_to_percentage_return,
    percentage_to_decimal_return,
)
from .price_difference import compute_price_difference, compute_price_difference_series
from .rolling import compute_rolling_returns
from .simple import compute_simple_return, compute_simple_return_series
from .total_return import compute_total_return
from .types import (
    MissingPeriodPolicy,
    NegativePriceReturnPolicy,
    PricePoint,
    ReturnObservation,
    ReturnType,
    RollingReturnWindow,
)
from .validation import (
    ReturnValidationIssue,
    ReturnValidationResult,
    validate_return_observation,
    validate_return_series,
)

__all__ = (
    # Core types & policies
    "ReturnType",
    "NegativePriceReturnPolicy",
    "MissingPeriodPolicy",
    "ExcessReturnMethodology",
    "AnnualisationBasis",
    "PricePoint",
    "ReturnObservation",
    "RollingReturnWindow",
    "ReturnValidationIssue",
    "ReturnValidationResult",
    # Return calculators
    "compute_simple_return",
    "compute_simple_return_series",
    "compute_log_return",
    "compute_log_return_series",
    "compute_price_difference",
    "compute_price_difference_series",
    "compute_percentage_change",
    "decimal_to_percentage_return",
    "percentage_to_decimal_return",
    "compute_excess_return",
    "compute_futures_roll_excess_return",
    "compute_total_return",
    "compute_cumulative_return",
    "compute_cumulative_series",
    "compute_rolling_returns",
    "compute_normalised_return",
    # Annualisation, missing periods & validation
    "annualise_simple_return",
    "annualise_log_return",
    "annualise_price_difference",
    "detect_missing_dates",
    "compute_scheduled_returns",
    "validate_return_observation",
    "validate_return_series",
)
