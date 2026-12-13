"""Instrument quantity models and contractual scopes."""

from enum import StrEnum


class LotSizeModel(StrEnum):
    FIXED_QUANTITY = "fixed_quantity"
    DELIVERY_RATE = "delivery_rate"
    PROFILED_RATE = "profiled_rate"
    VARIABLE_QUANTITY = "variable_quantity"
    INDEX_MULTIPLIER = "index_multiplier"
    BASKET = "basket"
    ENTITLEMENT = "entitlement"
    CUSTOM = "custom"


class QuantityProfileType(StrEnum):
    BASELOAD = "baseload"
    PEAKLOAD = "peakload"
    OFF_PEAK = "off_peak"
    WEEKEND = "weekend"
    SEASONAL = "seasonal"
    SHAPED = "shaped"
    SWING = "swing"
    NOMINATION_BASED = "nomination_based"
    METERED = "metered"
    CUSTOM = "custom"


class MultiplierType(StrEnum):
    FIXED_QUANTITY = "fixed_quantity"
    RATE_DURATION = "rate_duration"
    MONETARY = "monetary"
    INDEX_POINT = "index_point"
    PERCENTAGE = "percentage"
    BASKET = "basket"
    FORMULA = "formula"


class TradeSizeBasis(StrEnum):
    CONTRACTS = "contracts"
    LOTS = "lots"


class ToleranceScope(StrEnum):
    DAILY = "daily"
    MONTHLY = "monthly"
    CARGO = "cargo"
    CUMULATIVE = "cumulative"
    MEASUREMENT = "measurement"
