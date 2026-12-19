"""Rainbow payoffs on economically comparable commodity underlyings (Section 14.2)."""

from .base import (
    BaseRainbowPayoff,
    RainbowAssetSpec,
    RainbowComparableValues,
    RainbowComparisonBasis,
)
from .best_of import BestOfPayoff
from .conditional_basket import (
    ConditionalBasketRainbowPayoff,
    RainbowConditionStatistic,
)
from .maximum import MaximumRainbowPayoff, compute_rainbow_maximum
from .minimum import MinimumRainbowPayoff, compute_rainbow_minimum
from .multi_asset_digital import (
    RainbowDigitalMode,
    RainbowMultiAssetDigitalPayoff,
)
from .nth_best import NthBestPayoff
from .outperformance import OutperformancePayoff
from .ranked import RankedRainbowPayoff
from .validation import (
    RainbowValidationIssue,
    RainbowValidationReport,
    validate_rainbow_payoff,
)
from .worst_of import WorstOfPayoff

__all__ = (
    "RainbowComparisonBasis",
    "RainbowAssetSpec",
    "RainbowComparableValues",
    "BaseRainbowPayoff",
    "compute_rainbow_maximum",
    "MaximumRainbowPayoff",
    "compute_rainbow_minimum",
    "MinimumRainbowPayoff",
    "BestOfPayoff",
    "WorstOfPayoff",
    "OutperformancePayoff",
    "RankedRainbowPayoff",
    "NthBestPayoff",
    "RainbowDigitalMode",
    "RainbowMultiAssetDigitalPayoff",
    "RainbowConditionStatistic",
    "ConditionalBasketRainbowPayoff",
    "RainbowValidationIssue",
    "RainbowValidationReport",
    "validate_rainbow_payoff",
)
