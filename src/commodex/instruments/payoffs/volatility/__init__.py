"""Volatility payoffs — realised volatility, volatility swaps, capped swaps, options, and IV-linked (Section 17)."""

from .capped_volatility import CappedVolatilitySwapPayoff
from .implied_volatility_linked import ImpliedVolatilityLinkedPayoff
from .realised_volatility import RealisedVolatilityResult, compute_realised_volatility
from .validation import (
    VolatilityValidationIssue,
    VolatilityValidationReport,
    validate_volatility_payoff,
)
from .volatility_option import VolatilityOptionPayoff
from .volatility_swap import VolatilitySwapPayoff

__all__ = (
    "RealisedVolatilityResult",
    "compute_realised_volatility",
    "VolatilitySwapPayoff",
    "CappedVolatilitySwapPayoff",
    "VolatilityOptionPayoff",
    "ImpliedVolatilityLinkedPayoff",
    "VolatilityValidationIssue",
    "VolatilityValidationReport",
    "validate_volatility_payoff",
)
