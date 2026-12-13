"""Trading classifications shared with product definitions."""

from enum import StrEnum

from ..enums import MarketType, TradingMode


class ClearingEligibility(StrEnum):
    REQUIRED = "required"
    OPTIONAL = "optional"
    INELIGIBLE = "ineligible"


class PositionRuleType(StrEnum):
    POSITION_LIMIT = "position_limit"
    ACCOUNTABILITY_THRESHOLD = "accountability_threshold"
