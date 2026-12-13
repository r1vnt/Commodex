"""Independent classification dimensions for listed and bilateral instruments."""

from enum import StrEnum

from ...core.conventions.enums import SourceType as SpecificationSource

__all__ = [
    "InstrumentType",
    "MarketType",
    "CommoditySector",
    "SettlementType",
    "QuantityType",
    "PriceType",
    "SpecificationStatus",
    "SpecificationScope",
    "UnderlyingType",
    "SpecificationSource",
    "TradingMode",
    "DeliveryType",
]


class InstrumentType(StrEnum):
    SPOT = "spot"
    FORWARD = "forward"
    FUTURE = "future"
    SWAP = "swap"
    OPTION = "option"
    SPREAD = "spread"
    STRUCTURED = "structured"
    CUSTOM = "custom"


class MarketType(StrEnum):
    EXCHANGE = "exchange"
    OTC = "otc"
    PHYSICAL = "physical"
    AUCTION = "auction"
    TENDER = "tender"


class CommoditySector(StrEnum):
    ENERGY = "energy"
    METALS = "metals"
    INDUSTRIAL_METALS = "industrial_metals"
    PRECIOUS_METALS = "precious_metals"
    FERROUS_METALS = "ferrous_metals"
    CRITICAL_MINERALS = "critical_minerals"
    AGRICULTURE = "agriculture"
    LIVESTOCK = "livestock"
    DAIRY = "dairy"
    FERTILISERS = "fertilisers"
    CHEMICALS = "chemicals"
    ENVIRONMENTAL = "environmental"
    NUCLEAR = "nuclear"
    FORESTRY = "forestry"
    FREIGHT = "freight"
    WEATHER = "weather"
    WATER = "water"
    OTHER = "other"


class SettlementType(StrEnum):
    CASH = "cash"
    PHYSICAL = "physical"
    OPTIONAL = "optional"
    HYBRID = "hybrid"
    POSITION_CREATION = "position_creation"


class QuantityType(StrEnum):
    FIXED = "fixed"
    RATE_BASED = "rate_based"
    VARIABLE = "variable"
    FORMULA_BASED = "formula_based"


class PriceType(StrEnum):
    FIXED = "fixed"
    FLOATING = "floating"
    INDEX_LINKED = "index_linked"
    FORMULA = "formula"
    DIFFERENTIAL = "differential"


class SpecificationStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    DEPRECATED = "deprecated"
    DELISTED = "delisted"
    ARCHIVED = "archived"


class SpecificationScope(StrEnum):
    GLOBAL = "global"
    MARKET = "market"
    VENUE = "venue"
    PRODUCT = "product"
    SERIES = "series"
    CONTRACT = "contract"


class UnderlyingType(StrEnum):
    GRADE = "grade"
    COMMODITY_LOCATION = "commodity_location"
    FUTURES_PRODUCT = "futures_product"
    RATIO = "ratio"
    FREIGHT_INDEX = "freight_index"
    WEATHER_INDEX = "weather_index"
    CAPACITY = "capacity"
    EXTERNAL = "external"
    SPECIFICATION = "specification"
    COMMODITY = "commodity"
    FUTURE = "future"
    INDEX = "index"
    BENCHMARK = "benchmark"
    BASKET = "basket"
    SPREAD = "spread"
    ENTITLEMENT = "entitlement"


class TradingMode(StrEnum):
    CONTINUOUS = "continuous"
    AUCTION = "auction"
    BILATERAL = "bilateral"
    REQUEST_FOR_QUOTE = "request_for_quote"


class DeliveryType(StrEnum):
    DISCRETE = "discrete"
    CONTINUOUS = "continuous"
    PROFILED = "profiled"
    ENTITLEMENT_TRANSFER = "entitlement_transfer"
