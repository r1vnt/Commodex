"""Margin and collateral cashflows separating cash transfers, STM/CTM variation, and non-cash collateral."""

from __future__ import annotations

from .classification import (
    ClearingArrangementKind,
    CollateralAssetKind,
    CollateralSegregationKind,
    MarginSettlementModel,
    MarginTypeKind,
    economic_purpose_for_margin,
)
from .collateral import (
    CollateralActionKind,
    CollateralInterestSpec,
    CollateralSubstitutionResult,
    CollateralSubstitutionSpec,
    CollateralTransferOutcome,
    CollateralTransferSpec,
    NonCashCollateralObligation,
    build_additional_margin_transfer,
    build_collateral_interest,
    build_collateral_substitution,
    build_collateral_transfer,
    build_independent_amount_transfer,
)
from .collateral_returns import CollateralReturnOutcome, CollateralReturnSpec, build_collateral_return
from .initial_margin import InitialMarginOutcome, InitialMarginSpec, evaluate_initial_margin
from .maintenance_margin import MaintenanceMarginOutcome, MaintenanceMarginSpec, evaluate_maintenance_margin
from .margin_calls import MarginCallFulfilmentRecord, MarginCallRecord, MarginCallStatus, issue_margin_call
from .variation_margin import (
    TradeFill,
    VariationMarginResult,
    VariationMarginTransferOutcome,
    VariationMarginTransferSpec,
    build_variation_margin_transfer,
    calculate_settlement_correction,
    calculate_variation_margin,
)

__all__ = (
    "MarginTypeKind",
    "MarginSettlementModel",
    "CollateralAssetKind",
    "CollateralSegregationKind",
    "ClearingArrangementKind",
    "economic_purpose_for_margin",
    "CollateralActionKind",
    "NonCashCollateralObligation",
    "CollateralTransferSpec",
    "CollateralTransferOutcome",
    "CollateralSubstitutionSpec",
    "CollateralSubstitutionResult",
    "build_collateral_transfer",
    "build_independent_amount_transfer",
    "build_additional_margin_transfer",
    "build_collateral_substitution",
    "CollateralInterestSpec",
    "build_collateral_interest",
    "TradeFill",
    "VariationMarginResult",
    "VariationMarginTransferSpec",
    "VariationMarginTransferOutcome",
    "calculate_variation_margin",
    "calculate_settlement_correction",
    "build_variation_margin_transfer",
    "InitialMarginSpec",
    "InitialMarginOutcome",
    "evaluate_initial_margin",
    "MaintenanceMarginSpec",
    "MaintenanceMarginOutcome",
    "evaluate_maintenance_margin",
    "CollateralReturnSpec",
    "CollateralReturnOutcome",
    "build_collateral_return",
    "MarginCallStatus",
    "MarginCallFulfilmentRecord",
    "MarginCallRecord",
    "issue_margin_call",
)
