"""Quotation dimensions and application contexts."""

from enum import StrEnum

from ....core.conventions.enums import RoundingMode
from ....core.conventions.quotation import NegativePricePolicy, QuotationFormatStyle


class TickPurpose(StrEnum):
    TRADING = "trading"
    SETTLEMENT = "settlement"
    SPREAD = "spread"
    OPTION_PREMIUM = "option_premium"
    BLOCK_TRADE = "block_trade"
    STRIKE = "strike"


class QuotationBasis(StrEnum):
    OUTRIGHT = "outright"
    DIFFERENTIAL = "differential"
    PREMIUM = "premium"
    DISCOUNT = "discount"
    PERCENTAGE = "percentage"
    RATIO = "ratio"
    INDEX_POINTS = "index_points"
    YIELD = "yield"
    RATE = "rate"
    SPREAD = "spread"
    FREIGHT_INCLUSIVE = "freight_inclusive"
    DELIVERED = "delivered"
    EX_LOCATION = "ex_location"


class DifferentialRelationship(StrEnum):
    ADDITIVE = "additive"
    MULTIPLICATIVE = "multiplicative"
    CONTRACTUAL = "contractual"


__all__ = [
    "TickPurpose", "QuotationBasis", "DifferentialRelationship", "RoundingMode",
    "NegativePricePolicy", "QuotationFormatStyle",
]
