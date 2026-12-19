"""Range accrual, continuous range occupation, and corridor payoffs (Section 16.4)."""

from .accrual import RangeAccrualPayoff, RangeOccupationPayoff
from .base import (
    ContinuousOccupationEvidence,
    RangeMonitoringMode,
    RangeWindowSpec,
    is_in_range,
)
from .corridor import CorridorPayoff
from .validation import (
    RangeValidationIssue,
    RangeValidationReport,
    validate_range_payoff,
)

__all__ = (
    "RangeMonitoringMode",
    "RangeWindowSpec",
    "ContinuousOccupationEvidence",
    "is_in_range",
    "RangeAccrualPayoff",
    "RangeOccupationPayoff",
    "CorridorPayoff",
    "RangeValidationIssue",
    "RangeValidationReport",
    "validate_range_payoff",
)
