"""Shared vocabulary for convention definitions and resolution policies."""

import decimal
from enum import StrEnum

from ..calendar.enums import IntervalBoundary

__all__ = [
    "ConventionFamily",
    "ConventionScope",
    "ConventionStatus",
    "IntervalBoundary",
    "MissingDataPolicy",
    "OverridePolicy",
    "ResolutionPolicy",
    "RoundingMode",
    "SourceType",
]


class ConventionFamily(StrEnum):
    DAY_COUNT = "day_count"
    SETTLEMENT = "settlement"
    QUOTATION = "quotation"
    PRICING = "pricing"
    DELIVERY = "delivery"
    QUANTITY = "quantity"
    QUALITY = "quality"
    PAYMENT = "payment"
    CONTRACT = "contract"
    COLLATERAL = "collateral"
    TRADE = "trade"
    BENCHMARK = "benchmark"


class ConventionScope(StrEnum):
    GLOBAL = "global"
    JURISDICTION = "jurisdiction"
    MARKET = "market"
    EXCHANGE = "exchange"
    PRODUCT = "product"
    CONTRACT = "contract"


class ConventionStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    DEPRECATED = "deprecated"
    SUPERSEDED = "superseded"
    WITHDRAWN = "withdrawn"
    ARCHIVED = "archived"


class ResolutionPolicy(StrEnum):
    STRICT = "strict"
    PERMISSIVE = "permissive"
    EXPLICIT_ONLY = "explicit_only"


class OverridePolicy(StrEnum):
    ALLOW = "allow"
    DENY = "deny"
    REQUIRE_CONFIRMATION = "require_confirmation"


class SourceType(StrEnum):
    BUILTIN = "builtin"
    USER_DEFINED = "user_defined"
    EXTERNAL_PROVIDER = "external_provider"
    SYNTHETIC = "synthetic"


class MissingDataPolicy(StrEnum):
    ERROR = "error"
    SKIP = "skip"
    FALLBACK = "fallback"
    DEFER = "defer"


class RoundingMode(StrEnum):
    HALF_UP = "half_up"
    HALF_EVEN = "half_even"
    FLOOR = "floor"
    CEILING = "ceiling"
    TOWARDS_ZERO = "towards_zero"

    @property
    def decimal_rounding(self) -> str:
        """Return the rounding argument for Decimal.quantize and Units."""
        return {
            RoundingMode.HALF_UP: decimal.ROUND_HALF_UP,
            RoundingMode.HALF_EVEN: decimal.ROUND_HALF_EVEN,
            RoundingMode.FLOOR: decimal.ROUND_FLOOR,
            RoundingMode.CEILING: decimal.ROUND_CEILING,
            RoundingMode.TOWARDS_ZERO: decimal.ROUND_DOWN,
        }[self]
