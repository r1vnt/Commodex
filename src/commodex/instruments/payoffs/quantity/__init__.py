"""Quantity payoffs and contractual quantity optionality (Section 19)."""

from .base import BaseQuantityPayoff, QuantityBasis, QuantityEvaluation
from .conditional_quantity import ConditionalQuantityPayoff
from .cumulative import CumulativeQuantityPayoff, CumulativeQuantityStatus
from .deficiency import (
    DeficiencyOutcome,
    DeficiencyPaymentBasis,
    DeficiencyPaymentSpec,
    DeficiencyQuantityPayoff,
    compute_deficiency_quantity,
)
from .excess import ExcessQuantityPayoff, compute_excess_quantity
from .fixed import FixedQuantityPayoff
from .maximum import MaximumQuantityMode, MaximumQuantityPayoff
from .metered import MeteredQuantityPayoff
from .minimum import MinimumQuantityMode, MinimumQuantityPayoff
from .nominated import NominatedQuantityPayoff
from .production_linked import ProductionLinkedQuantityPayoff
from .profiled import ProfileBlockSpec, ProfiledQuantityPayoff
from .quantity_option import QuantityOptionPayoff
from .rate_based import RateBasedQuantityPayoff, compute_rate_quantity
from .tiered import (
    QuantityTierBand,
    TierAllocationMode,
    TieredQuantityOutcome,
    TieredQuantityPayoff,
)
from .tolerance import (
    QuantityToleranceBand,
    ToleranceCheckResult,
    ToleranceQuantityPayoff,
    ToleranceStatus,
    compute_tolerance_band,
    evaluate_quantity_tolerance,
)
from .validation import (
    QuantityValidationIssue,
    QuantityValidationReport,
    validate_quantity_payoff,
)
from .variable import VariableQuantityPayoff

__all__ = (
    "QuantityBasis",
    "QuantityEvaluation",
    "BaseQuantityPayoff",
    "FixedQuantityPayoff",
    "compute_rate_quantity",
    "RateBasedQuantityPayoff",
    "ProfileBlockSpec",
    "ProfiledQuantityPayoff",
    "VariableQuantityPayoff",
    "NominatedQuantityPayoff",
    "MeteredQuantityPayoff",
    "ProductionLinkedQuantityPayoff",
    "MinimumQuantityMode",
    "MinimumQuantityPayoff",
    "MaximumQuantityMode",
    "MaximumQuantityPayoff",
    "ToleranceStatus",
    "QuantityToleranceBand",
    "ToleranceCheckResult",
    "compute_tolerance_band",
    "evaluate_quantity_tolerance",
    "ToleranceQuantityPayoff",
    "TierAllocationMode",
    "QuantityTierBand",
    "TieredQuantityOutcome",
    "TieredQuantityPayoff",
    "CumulativeQuantityStatus",
    "CumulativeQuantityPayoff",
    "DeficiencyPaymentBasis",
    "DeficiencyPaymentSpec",
    "DeficiencyOutcome",
    "compute_deficiency_quantity",
    "DeficiencyQuantityPayoff",
    "compute_excess_quantity",
    "ExcessQuantityPayoff",
    "QuantityOptionPayoff",
    "ConditionalQuantityPayoff",
    "QuantityValidationIssue",
    "QuantityValidationReport",
    "validate_quantity_payoff",
)
