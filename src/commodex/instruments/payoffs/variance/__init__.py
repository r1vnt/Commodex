"""Variance payoffs — realised variance, variance swaps, capped, corridor, conditional, spread, and forward-starting (Section 17)."""

from .annualised_variance import AnnualisedVariancePayoff, annualise_realised_variance
from .base import (
    BaseVariancePayoff,
    ComputedReturnSample,
    EstimatorKind,
    OvernightReturnTreatment,
    VarianceMethodology,
    VarianceQuotationBasis,
    compute_returns_from_methodology,
    convert_variance_to_quote_basis,
    convert_volatility_to_quote_basis,
    extract_price_points,
)
from .capped_variance import CappedVarianceSwapPayoff
from .conditional_variance import ConditionalVarianceSwapPayoff
from .corridor_variance import (
    CorridorDenominatorMode,
    CorridorReferenceSide,
    CorridorVarianceSwapPayoff,
)
from .forward_starting_variance import ForwardStartingVarianceSwapPayoff
from .realised_variance import RealisedVarianceResult, compute_realised_variance
from .validation import (
    VarianceValidationIssue,
    VarianceValidationReport,
    validate_variance_payoff,
)
from .variance_of_spread import VarianceOfSpreadPayoff
from .variance_swap import VarianceSwapPayoff, variance_notional_from_vega

__all__ = (
    "VarianceQuotationBasis",
    "EstimatorKind",
    "OvernightReturnTreatment",
    "VarianceMethodology",
    "ComputedReturnSample",
    "extract_price_points",
    "compute_returns_from_methodology",
    "convert_variance_to_quote_basis",
    "convert_volatility_to_quote_basis",
    "BaseVariancePayoff",
    "RealisedVarianceResult",
    "compute_realised_variance",
    "annualise_realised_variance",
    "AnnualisedVariancePayoff",
    "variance_notional_from_vega",
    "VarianceSwapPayoff",
    "CappedVarianceSwapPayoff",
    "CorridorReferenceSide",
    "CorridorDenominatorMode",
    "CorridorVarianceSwapPayoff",
    "ConditionalVarianceSwapPayoff",
    "VarianceOfSpreadPayoff",
    "ForwardStartingVarianceSwapPayoff",
    "VarianceValidationIssue",
    "VarianceValidationReport",
    "validate_variance_payoff",
)
