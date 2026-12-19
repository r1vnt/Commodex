"""Digital, binary, touch, multi-asset, and parametric commodity payoffs (Section 10)."""

from __future__ import annotations

from .asset_or_nothing import AssetOrNothingPayoff
from .base import (
    AssetDeliveryMode,
    BaseDigitalPayoff,
    DigitalPayoutSpec,
    DigitalSettlementTiming,
    EntitlementAssetOutcome,
    PhysicalAssetOutcome,
)
from .binary_call import BinaryCallPayoff
from .binary_put import BinaryPutPayoff
from .cash_or_nothing import CashOrNothingPayoff, evaluate_cash_or_nothing
from .conditional_amount import ConditionalAmountPayoff
from .double_no_touch import DoubleNoTouchPayoff
from .double_touch import DoubleTouchMode, DoubleTouchPayoff
from .multi_asset import MultiAssetDigitalPayoff
from .no_touch import NoTouchPayoff
from .one_touch import OneTouchPayoff
from .quantity_or_nothing import QuantityOrNothingPayoff
from .range_digital import RangeDigitalPayoff
from .threshold import (
    CompositeThresholdCondition,
    LogicalCombinator,
    MonitoringStyle,
    ThresholdCondition,
    ThresholdDirection,
    ThresholdEvaluation,
    TriggerStatus,
    evaluate_composite_threshold,
    evaluate_threshold,
    evaluate_threshold_value,
)
from .validation import DigitalValidationIssue, DigitalValidationReport, validate_digital_payoff

__all__ = (
    # Thresholds & 3-valued trigger logic
    "MonitoringStyle",
    "ThresholdDirection",
    "LogicalCombinator",
    "TriggerStatus",
    "ThresholdEvaluation",
    "ThresholdCondition",
    "CompositeThresholdCondition",
    "evaluate_threshold_value",
    "evaluate_threshold",
    "evaluate_composite_threshold",
    # Base, timing & typed delivery outcomes
    "DigitalSettlementTiming",
    "AssetDeliveryMode",
    "DigitalPayoutSpec",
    "PhysicalAssetOutcome",
    "EntitlementAssetOutcome",
    "BaseDigitalPayoff",
    # Digital payoff structures
    "CashOrNothingPayoff",
    "evaluate_cash_or_nothing",
    "AssetOrNothingPayoff",
    "QuantityOrNothingPayoff",
    "BinaryCallPayoff",
    "BinaryPutPayoff",
    "RangeDigitalPayoff",
    "OneTouchPayoff",
    "NoTouchPayoff",
    "DoubleTouchMode",
    "DoubleTouchPayoff",
    "DoubleNoTouchPayoff",
    "MultiAssetDigitalPayoff",
    "ConditionalAmountPayoff",
    # Validation
    "DigitalValidationIssue",
    "DigitalValidationReport",
    "validate_digital_payoff",
)
