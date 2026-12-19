"""Volatility, variance, covariance, and correlation observables package (Section 14).

Represents externally supplied volatility points, term-structure points, risk reversals,
butterflies, variances, covariances, and pairwise correlations with strict dimensional
isolation between normal, lognormal, and shifted-lognormal conventions.

Surface calibration (SABR/SVI), implied-volatility inversion, stochastic volatility models,
correlation-matrix calibration, and option pricing belong in future quantitative infrastructure.
"""

from __future__ import annotations

from .annualisation import (
    AnnualisationBasis,
    annualisation_factor,
    annualise_volatility,
    deannualise_volatility,
    square_root_of_time_factor,
)
from .atm import create_atm_volatility
from .base import (
    BaseVolatilityObservable,
    VolatilityObservationRegistry,
    VolatilityProviderProtocol,
)
from .butterfly import create_butterfly, derive_butterfly_from_wings
from .correlation import create_correlation_observation
from .covariance import covariance_from_correlation_and_vols, create_covariance_observation
from .delta_quoted import create_delta_quoted_volatility
from .enums import (
    ATMConvention,
    CorrelationMeasureType,
    DeltaType,
    OptionWing,
    ReturnBasis,
    VolatilityModelConvention,
    VolatilityQuoteCoordinate,
    VolatilityQuoteScale,
    VolatilityType,
)
from .historical import create_historical_volatility
from .implied import create_implied_volatility
from .lognormal import create_lognormal_volatility
from .normal import create_normal_volatility
from .quotation_conventions import ensure_compatible_volatility_conventions
from .realised import create_realised_volatility
from .risk_reversal import create_risk_reversal, derive_risk_reversal_from_wings
from .shifted_lognormal import create_shifted_lognormal_volatility
from .strike_quoted import create_strike_quoted_volatility
from .term_structure import create_volatility_term_structure, term_structure_from_observations
from .types import (
    ButterflyObservation,
    CorrelationObservation,
    CovarianceObservation,
    RiskReversalObservation,
    VarianceObservation,
    VolatilityObservation,
    VolatilityQuotationConvention,
    VolatilityTermStructureObservation,
    VolatilityTermStructurePoint,
)
from .validation import (
    VolatilityValidationIssue,
    VolatilityValidationResult,
    validate_correlation_observation,
    validate_volatility_observation,
    validate_volatility_term_structure,
)
from .variance import (
    create_variance_observation,
    variance_from_volatility,
    volatility_from_variance,
)

__all__ = (
    # Enums & Core annualisation
    "AnnualisationBasis",
    "VolatilityType",
    "VolatilityModelConvention",
    "VolatilityQuoteCoordinate",
    "VolatilityQuoteScale",
    "ATMConvention",
    "DeltaType",
    "OptionWing",
    "CorrelationMeasureType",
    "ReturnBasis",
    # Core types
    "VolatilityQuotationConvention",
    "VolatilityObservation",
    "RiskReversalObservation",
    "ButterflyObservation",
    "VolatilityTermStructurePoint",
    "VolatilityTermStructureObservation",
    "VarianceObservation",
    "CorrelationObservation",
    "CovarianceObservation",
    "VolatilityValidationIssue",
    "VolatilityValidationResult",
    # External provider socket & registry
    "BaseVolatilityObservable",
    "VolatilityProviderProtocol",
    "VolatilityObservationRegistry",
    # Annualisation & convention guards
    "annualisation_factor",
    "square_root_of_time_factor",
    "annualise_volatility",
    "deannualise_volatility",
    "ensure_compatible_volatility_conventions",
    # Volatility constructors
    "create_implied_volatility",
    "create_realised_volatility",
    "create_historical_volatility",
    "create_normal_volatility",
    "create_lognormal_volatility",
    "create_shifted_lognormal_volatility",
    "create_atm_volatility",
    "create_strike_quoted_volatility",
    "create_delta_quoted_volatility",
    # Skew, term structure, variance, correlation & covariance
    "create_risk_reversal",
    "derive_risk_reversal_from_wings",
    "create_butterfly",
    "derive_butterfly_from_wings",
    "create_volatility_term_structure",
    "term_structure_from_observations",
    "create_variance_observation",
    "variance_from_volatility",
    "volatility_from_variance",
    "create_correlation_observation",
    "create_covariance_observation",
    "covariance_from_correlation_and_vols",
    # Validation
    "validate_volatility_observation",
    "validate_correlation_observation",
    "validate_volatility_term_structure",
)
