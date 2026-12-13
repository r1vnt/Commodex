"""Enumerated vocabularies for commercial commodity quotation conventions."""

from __future__ import annotations

from enum import StrEnum

__all__ = [
    "NegativePricePolicy",
    "PriceBasisKind",
    "PriceDirection",
    "QuotationBasisType",
    "QuotationFormatStyle",
    "QuotationPreset",
    "QuotationStyle",
    "SpreadQuotationMode",
    "SpreadType",
]


class QuotationStyle(StrEnum):
    """Commercial structure of a commodity market quotation."""

    CURRENCY_PER_UNIT = "currency_per_unit"
    """Currency (major or minor unit) per physical quantity unit."""

    CURRENCY_PER_TIME = "currency_per_time"
    """Currency per time unit (e.g., freight or time-charter rate)."""

    CURRENCY_PER_LOT = "currency_per_lot"
    """Currency per standardised contract lot."""

    CAPACITY_CHARGE = "capacity_charge"
    """Currency per capacity unit per period (e.g., EUR/MW/month)."""

    BENCHMARK_DIFFERENTIAL = "benchmark_differential"
    """Signed premium or discount relative to a reference benchmark."""

    INDEX_POINTS = "index_points"
    """Quotation expressed in dimensionless index points."""

    PERCENTAGE_OF_BENCHMARK = "percentage_of_benchmark"
    """Quotation expressed as a percentage of a reference benchmark."""

    BASIS_POINTS = "basis_points"
    """Financial spread quotation expressed in basis points (1 bp = 0.01%)."""


class QuotationPreset(StrEnum):
    """Canonical supported commodity quotation conventions."""

    USD_PER_BBL = "usd_per_bbl"
    USD_PER_MMBTU = "usd_per_mmbtu"
    EUR_PER_MWH = "eur_per_mwh"
    GBP_PENCE_PER_THERM = "gbp_pence_per_therm"
    US_CENTS_PER_BUSHEL = "us_cents_per_bushel"
    USD_PER_TONNE = "usd_per_tonne"
    USD_PER_TROY_OUNCE = "usd_per_troy_ounce"
    USD_PER_DAY = "usd_per_day"
    USD_PER_LOT = "usd_per_lot"
    EUR_PER_MW_PER_MONTH = "eur_per_mw_per_month"
    USD_PER_MMBTU_PREMIUM = "usd_per_mmbtu_premium"
    INDEX_POINTS = "index_points"
    PERCENTAGE_OF_BENCHMARK = "percentage_of_benchmark"
    BASIS_POINTS = "basis_points"


class PriceBasisKind(StrEnum):
    """Whether a quotation represents an outright level, differential, or relative measure."""

    OUTRIGHT = "outright"
    DIFFERENTIAL = "differential"
    RELATIVE_PERCENTAGE = "relative_percentage"
    INDEX_POINTS = "index_points"
    BASIS_POINTS = "basis_points"
    CAPACITY = "capacity"
    CHARTER_RATE = "charter_rate"
    LOT_PRICE = "lot_price"
    RATIO = "ratio"


class QuotationBasisType(StrEnum):
    """Commercial basis context of a quoted commodity price."""

    FLAT_PRICE = "flat_price"
    BENCHMARK_PLUS_DIFFERENTIAL = "benchmark_plus_differential"
    DELIVERED = "delivered"
    FOB = "fob"
    CIF = "cif"
    EX_WORKS = "ex_works"
    HUB = "hub"
    WELLHEAD = "wellhead"
    WAREHOUSE = "warehouse"
    BASIS_POINT_SPREAD = "basis_point_spread"
    PERCENTAGE_PAYABILITY = "percentage_payability"
    CAPACITY_RESERVATION = "capacity_reservation"
    TIME_CHARTER = "time_charter"
    INDEX_LEVEL = "index_level"


class PriceDirection(StrEnum):
    """Sign and directional interpretation of quoted price movements."""

    STANDARD = "standard"
    """Higher quoted number represents a higher economic price."""

    INVERSE = "inverse"
    """Higher quoted number represents a lower economic price."""

    PREMIUM_DISCOUNT = "premium_discount"
    """Positive quote represents a premium over benchmark; negative represents a discount."""

    SPREAD = "spread"
    """Signed difference between long/primary and short/reference legs."""


class NegativePricePolicy(StrEnum):
    """Contractual treatment of negative and zero quoted prices."""

    PROHIBITED = "prohibited"
    """Negative prices are disallowed (strictly positive unless allow_zero=True)."""

    ZERO_FLOOR = "zero_floor"
    """Prices must be non-negative (>= 0)."""

    ALLOWED = "allowed"
    """Negative, zero, and positive prices are all contractually permitted."""

    BOUNDED = "bounded"
    """Prices must fall within explicit contractual bounds (which may include negative floors)."""


class QuotationFormatStyle(StrEnum):
    """Display notation style for quoted market prices."""

    DECIMAL = "decimal"
    FRACTIONAL_EIGHTHS = "fractional_eighths"
    FRACTIONAL_QUARTERS = "fractional_quarters"
    PERCENTAGE = "percentage"
    BASIS_POINTS = "basis_points"
    POINTS = "points"


class SpreadType(StrEnum):
    """Canonical commodity spread quotation classifications."""

    CALENDAR_SPREAD = "calendar_spread"
    """Difference between delivery periods."""

    LOCATION_SPREAD = "location_spread"
    """Difference between delivery locations."""

    QUALITY_SPREAD = "quality_spread"
    """Difference between commodity grades or specifications."""

    BASIS_SPREAD = "basis_spread"
    """Difference relative to a reference benchmark."""

    CRACK_SPREAD = "crack_spread"
    """Refined petroleum products relative to crude oil."""

    SPARK_SPREAD = "spark_spread"
    """Electricity relative to natural gas input."""

    DARK_SPREAD = "dark_spread"
    """Electricity relative to coal input."""

    CLEAN_SPARK_SPREAD = "clean_spark_spread"
    """Spark spread incorporating carbon emissions costs."""

    CLEAN_DARK_SPREAD = "clean_dark_spread"
    """Dark spread incorporating carbon emissions costs."""

    CRUSH_SPREAD = "crush_spread"
    """Processed oilseed products relative to oilseed input."""

    RATIO_SPREAD = "ratio_spread"
    """Spread quotation expressed as a ratio between legs."""


class SpreadQuotationMode(StrEnum):
    """Mathematical quotation structure of a spread."""

    DIFFERENCE = "difference"
    """Signed linear combination of legs."""

    RATIO = "ratio"
    """Ratio of numerator leg(s) to denominator leg(s)."""
