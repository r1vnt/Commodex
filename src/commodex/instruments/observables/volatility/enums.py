"""Enumerations for volatility, variance, and correlation observables (Section 14.1)."""

from __future__ import annotations

from enum import StrEnum

from ....core.conventions.day_count.annualisation import AnnualisationBasis

__all__ = (
    "AnnualisationBasis",
    "VolatilityType",
    "VolatilityModelConvention",
    "VolatilityQuoteCoordinate",
    "VolatilityQuoteScale",
    "ATMConvention",
    "DeltaType",
    "OptionWing",
    "CorrelationMeasureType",
    "ReturnBasis",
)


class VolatilityType(StrEnum):
    """Source/nature of a volatility observation."""

    IMPLIED = "implied"
    REALISED = "realised"
    HISTORICAL = "historical"


class VolatilityModelConvention(StrEnum):
    """Dimensional volatility convention — normal, lognormal, and shifted lognormal are NOT interchangeable."""

    NORMAL = "normal"
    LOGNORMAL = "lognormal"
    SHIFTED_LOGNORMAL = "shifted_lognormal"


class VolatilityQuoteCoordinate(StrEnum):
    """Coordinate system along which a volatility point is quoted."""

    ATM = "atm"
    STRIKE = "strike"
    DELTA = "delta"
    MONEYNESS = "moneyness"
    RISK_REVERSAL = "risk_reversal"
    BUTTERFLY = "butterfly"
    TERM_POINT = "term_point"
    CUSTOM = "custom"


class VolatilityQuoteScale(StrEnum):
    """Dimensional quoting scale of a volatility figure."""

    DECIMAL = "decimal"
    PERCENT = "percent"
    PRICE_UNIT_VOLATILITY = "price_unit_volatility"
    BASIS_POINTS = "basis_points"


class ATMConvention(StrEnum):
    """Definition of at-the-money reference point."""

    ATMF = "atmf"
    ATMS = "atms"
    DELTA_NEUTRAL_STRADDLE = "delta_neutral_straddle"
    STRIKE_EQUALS_FORWARD = "strike_equals_forward"
    CUSTOM = "custom"


class DeltaType(StrEnum):
    """Option delta quotation convention for delta-quoted volatility points."""

    SPOT_DELTA = "spot_delta"
    FORWARD_DELTA = "forward_delta"
    PREMIUM_ADJUSTED_SPOT_DELTA = "premium_adjusted_spot_delta"
    PREMIUM_ADJUSTED_FORWARD_DELTA = "premium_adjusted_forward_delta"
    FUTURES_DELTA = "futures_delta"


class OptionWing(StrEnum):
    """Option payoff side associated with a quoted volatility point."""

    CALL = "call"
    PUT = "put"
    STRADDLE = "straddle"
    BOTH = "both"


class CorrelationMeasureType(StrEnum):
    """Statistical or market-implied definition of a correlation observation."""

    PEARSON = "pearson"
    SPEARMAN = "spearman"
    KENDALL = "kendall"
    IMPLIED = "implied"
    EXTERNALLY_SUPPLIED = "externally_supplied"
    CUSTOM = "custom"


class ReturnBasis(StrEnum):
    """Return definition underlying realised volatility, variance, covariance, or correlation."""

    LOG_RETURN = "log_return"
    SIMPLE_RETURN = "simple_return"
    PRICE_CHANGE = "price_change"
    CUSTOM = "custom"
