"""Processing payoffs — generic input-output conversion, tolling, refining, smelting, crush, generation, H2, biofuels (Section 22.3)."""

from .base import BaseProcessingPayoff, ProcessCategory, ProcessStreamSpec
from .byproduct import ByproductSpec, evaluate_byproducts
from .conversion import ConversionFlows, compute_conversion_flows
from .coproduct import CoproductSpec, evaluate_coproducts
from .crush_margin import CrushMarginPayoff
from .emissions_adjustment import EmissionsAdjustmentSpec, evaluate_emissions_cost
from .generation_margin import GenerationMarginPayoff
from .heat_rate import HeatRateSpec
from .input_cost import ProcessInputCostPayoff
from .output_revenue import ProcessOutputRevenuePayoff
from .processing_margin import ProcessingMarginBreakdown, ProcessingMarginPayoff
from .refining_margin import RefiningMarginPayoff
from .smelting_margin import SmeltingMarginPayoff
from .tolling_fee import TollingFeePayoff
from .validation import (
    ProcessingValidationIssue,
    ProcessingValidationReport,
    validate_processing_payoff,
)
from .yield_adjustment import YieldAdjustmentSpec, resolve_effective_yield

__all__ = (
    "ProcessCategory",
    "ProcessStreamSpec",
    "BaseProcessingPayoff",
    "ConversionFlows",
    "compute_conversion_flows",
    "HeatRateSpec",
    "YieldAdjustmentSpec",
    "resolve_effective_yield",
    "CoproductSpec",
    "evaluate_coproducts",
    "ByproductSpec",
    "evaluate_byproducts",
    "EmissionsAdjustmentSpec",
    "evaluate_emissions_cost",
    "ProcessInputCostPayoff",
    "ProcessOutputRevenuePayoff",
    "ProcessingMarginBreakdown",
    "ProcessingMarginPayoff",
    "TollingFeePayoff",
    "RefiningMarginPayoff",
    "SmeltingMarginPayoff",
    "CrushMarginPayoff",
    "GenerationMarginPayoff",
    "ProcessingValidationIssue",
    "ProcessingValidationReport",
    "validate_processing_payoff",
)
