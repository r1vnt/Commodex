"""Futures errors, derived from the instrument-wide hierarchy.

Every futures error derives from :class:`FuturesError`, which derives from the
Base :class:`~..base.exceptions.InstrumentError`; validation errors also derive
from :class:`~..base.exceptions.InstrumentValidationError` (a ``ValueError``),
so callers catching the instrument-wide classes still catch them.
"""

from __future__ import annotations

from ..base.exceptions import (
    InstrumentError,
    InstrumentValidationError,
    InvalidInstrumentError,
    InvalidInstrumentQuantityError,
    UnsupportedInstrumentCapabilityError,
)

__all__ = [
    "FuturesError",
    "FuturesHoldingError",
    "FuturesInstrumentError",
    "FuturesValidationError",
    "InvalidFuturesContractError",
    "InvalidFuturesMaturityError",
    "InvalidFuturesPriceError",
    "InvalidFuturesQuantityError",
    "InvalidFuturesStrategyError",
    "UnsupportedFuturesTypeError",
]


class FuturesError(InstrumentError):
    default_code = "FUT_ERROR"


FuturesInstrumentError = FuturesError


class FuturesValidationError(InstrumentValidationError, FuturesError):
    default_code = "FUT_VALIDATION"


class InvalidFuturesContractError(FuturesValidationError, InvalidInstrumentError):
    default_code = "FUT_INVALID_CONTRACT"


class InvalidFuturesMaturityError(FuturesValidationError):
    default_code = "FUT_INVALID_MATURITY"


class InvalidFuturesPriceError(FuturesValidationError):
    default_code = "FUT_INVALID_PRICE"


class InvalidFuturesQuantityError(FuturesValidationError, InvalidInstrumentQuantityError):
    default_code = "FUT_INVALID_QUANTITY"


class InvalidFuturesStrategyError(FuturesValidationError):
    default_code = "FUT_INVALID_STRATEGY"


class FuturesHoldingError(FuturesValidationError):
    default_code = "FUT_HOLDING"


class UnsupportedFuturesTypeError(FuturesError, UnsupportedInstrumentCapabilityError):
    default_code = "FUT_UNSUPPORTED"
