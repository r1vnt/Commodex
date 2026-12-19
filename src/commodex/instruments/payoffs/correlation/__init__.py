"""Correlation and covariance payoffs (Section 17.4 & 17.5)."""

from .basket_correlation import (
    BasketCorrelationMember,
    BasketCorrelationPayoff,
    BasketCorrelationResult,
    compute_basket_correlation,
)
from .correlation_swap import CorrelationSwapPayoff
from .covariance import RealisedCovarianceResult, compute_realised_covariance
from .covariance_swap import CovarianceSwapPayoff
from .pairwise import PairwiseCorrelationPayoff
from .realised_correlation import (
    CorrelationMethodology,
    CorrelationQuotationBasis,
    RealisedCorrelationResult,
    ZeroVariancePolicy,
    align_paired_price_series,
    compute_realised_correlation,
    convert_correlation_to_quote_basis,
)
from .validation import (
    CorrelationValidationIssue,
    CorrelationValidationReport,
    validate_correlation_payoff,
)

__all__ = (
    "ZeroVariancePolicy",
    "CorrelationQuotationBasis",
    "CorrelationMethodology",
    "RealisedCorrelationResult",
    "align_paired_price_series",
    "convert_correlation_to_quote_basis",
    "compute_realised_correlation",
    "PairwiseCorrelationPayoff",
    "BasketCorrelationMember",
    "BasketCorrelationResult",
    "compute_basket_correlation",
    "BasketCorrelationPayoff",
    "CorrelationSwapPayoff",
    "RealisedCovarianceResult",
    "compute_realised_covariance",
    "CovarianceSwapPayoff",
    "CorrelationValidationIssue",
    "CorrelationValidationReport",
    "validate_correlation_payoff",
)
