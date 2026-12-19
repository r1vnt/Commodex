"""Insurance and parametric payoffs — indemnity, parametric, crop, weather, interruption, layers, limits (Section 27)."""

from .aggregate_limit import AggregateLimitEvaluation, AggregateLimitPayoff, apply_aggregate_limit
from .base import BaseInsurancePayoff, ExternalClaimEligibility, resolve_external_claim_eligibility
from .crop_revenue import CropRevenueProtectionPayoff
from .crop_yield import CropYieldProtectionPayoff
from .deductible import DeductibleKind, DeductiblePayoff, DeductibleSpec, apply_deductible
from .indemnity import IndemnityPayoff, compute_indemnity_payout
from .interruption import InterruptionPayoff
from .layered import (
    CoverageLayerSpec,
    LayeredCoverageEvaluation,
    LayeredCoveragePayoff,
    evaluate_coverage_layers,
)
from .parametric import (
    ParametricPayoutMode,
    ParametricPayoff,
    ParametricStepTier,
    ParametricTriggerDirection,
    evaluate_parametric_index,
)
from .payout_limit import PayoutLimitPayoff, PayoutLimitSpec, apply_payout_limit
from .production_shortfall import InsuranceProductionShortfallPayoff
from .rainfall_protection import RainfallProtectionPayoff
from .temperature_protection import TemperatureProtectionPayoff
from .validation import (
    InsuranceValidationIssue,
    InsuranceValidationReport,
    validate_insurance_payoff,
)

__all__ = (
    "ExternalClaimEligibility",
    "resolve_external_claim_eligibility",
    "BaseInsurancePayoff",
    "DeductibleKind",
    "DeductibleSpec",
    "apply_deductible",
    "DeductiblePayoff",
    "PayoutLimitSpec",
    "apply_payout_limit",
    "PayoutLimitPayoff",
    "AggregateLimitEvaluation",
    "apply_aggregate_limit",
    "AggregateLimitPayoff",
    "CoverageLayerSpec",
    "LayeredCoverageEvaluation",
    "evaluate_coverage_layers",
    "LayeredCoveragePayoff",
    "compute_indemnity_payout",
    "IndemnityPayoff",
    "ParametricPayoutMode",
    "ParametricTriggerDirection",
    "ParametricStepTier",
    "evaluate_parametric_index",
    "ParametricPayoff",
    "CropYieldProtectionPayoff",
    "CropRevenueProtectionPayoff",
    "InsuranceProductionShortfallPayoff",
    "RainfallProtectionPayoff",
    "TemperatureProtectionPayoff",
    "InterruptionPayoff",
    "InsuranceValidationIssue",
    "InsuranceValidationReport",
    "validate_insurance_payoff",
)
