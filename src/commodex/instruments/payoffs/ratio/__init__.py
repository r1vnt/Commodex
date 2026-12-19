"""Commodity ratio payoffs ``R = (a * S_1) / (b * S_2)`` and ratio options (Section 15)."""

from .base import (
    BaseRatioPayoff,
    RatioLegSpec,
    RatioLevelEvaluation,
)
from .conversion_ratio import ConversionRatioPayoff
from .denominator_policy import (
    DenominatorEvaluation,
    DenominatorPolicy,
    NegativeDenominatorAction,
    ZeroDenominatorAction,
    evaluate_ratio_quotient,
)
from .price_ratio import PriceRatioPayoff
from .quantity_ratio import QuantityRatioPayoff
from .ratio_call import RatioCallPayoff, evaluate_ratio_call
from .ratio_put import RatioPutPayoff, evaluate_ratio_put
from .relative_performance import RelativePerformancePayoff
from .validation import (
    RatioValidationIssue,
    RatioValidationReport,
    validate_ratio_payoff,
)

__all__ = (
    "ZeroDenominatorAction",
    "NegativeDenominatorAction",
    "DenominatorPolicy",
    "DenominatorEvaluation",
    "evaluate_ratio_quotient",
    "RatioLegSpec",
    "RatioLevelEvaluation",
    "BaseRatioPayoff",
    "PriceRatioPayoff",
    "QuantityRatioPayoff",
    "RelativePerformancePayoff",
    "ConversionRatioPayoff",
    "evaluate_ratio_call",
    "RatioCallPayoff",
    "evaluate_ratio_put",
    "RatioPutPayoff",
    "RatioValidationIssue",
    "RatioValidationReport",
    "validate_ratio_payoff",
)
