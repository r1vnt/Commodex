"""Collateral conventions package — exchange-cleared and bilateral collateral rules."""

from __future__ import annotations

from .eligibility import (
    CollateralEligibilityConvention,
    ConcentrationLimitRule,
    EligibleCollateralAsset,
    RehypothecationConvention,
    SegregationConvention,
)
from .enums import (
    CollateralArrangementType,
    CollateralAssetClass,
    CollateralPartyRole,
    CollateralTransferStructure,
    ConcentrationLimitBasis,
    HaircutMethod,
    MarginFrequencyType,
    MarginRoundingDirection,
    MarginType,
    NegativeRatePolicy,
    RehypothecationPermission,
    RemunerationCompounding,
    SegregationModel,
    SubstitutionSettlementOrder,
)
from .haircuts import (
    CollateralHaircutRule,
    HaircutScheduleConvention,
    HaircutTier,
)
from .margin_currency import MarginCurrencyConvention
from .margin_frequency import MarginFrequencyConvention
from .minimum_transfer import MinimumTransferAmountConvention
from .remuneration import (
    CashCollateralRemunerationRule,
    CollateralRemunerationConvention,
)
from .substitution import CollateralSubstitutionConvention
from .thresholds import ExposureThresholdConvention, ThresholdTier
from .types import CollateralContext, CollateralConvention, CollateralReference
from .validation import (
    CollateralValidationError,
    ensure_valid_collateral_convention,
    validate_collateral_convention,
)

__all__ = [
    "CashCollateralRemunerationRule",
    "CollateralArrangementType",
    "CollateralAssetClass",
    "CollateralContext",
    "CollateralConvention",
    "CollateralEligibilityConvention",
    "CollateralHaircutRule",
    "CollateralPartyRole",
    "CollateralReference",
    "CollateralRemunerationConvention",
    "CollateralSubstitutionConvention",
    "CollateralTransferStructure",
    "CollateralValidationError",
    "ConcentrationLimitBasis",
    "ConcentrationLimitRule",
    "EligibleCollateralAsset",
    "ExposureThresholdConvention",
    "HaircutMethod",
    "HaircutScheduleConvention",
    "HaircutTier",
    "MarginCurrencyConvention",
    "MarginFrequencyConvention",
    "MarginFrequencyType",
    "MarginRoundingDirection",
    "MarginType",
    "MinimumTransferAmountConvention",
    "NegativeRatePolicy",
    "RehypothecationConvention",
    "RehypothecationPermission",
    "RemunerationCompounding",
    "SegregationConvention",
    "SegregationModel",
    "SubstitutionSettlementOrder",
    "ThresholdTier",
    "ensure_valid_collateral_convention",
    "validate_collateral_convention",
]
