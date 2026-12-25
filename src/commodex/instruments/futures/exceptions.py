"""Futures errors, derived from the instrument-wide hierarchy.

Every futures error derives from :class:`FuturesError`, which derives from the
Base :class:`~..base.exceptions.InstrumentError`; validation errors also derive
from :class:`~..base.exceptions.InstrumentValidationError` (a ``ValueError``),
so callers catching the instrument-wide classes still catch them.
"""

from __future__ import annotations

from ..base.exceptions import (
    InstrumentError,
    InstrumentResolutionError,
    InstrumentSerialisationError,
    InstrumentValidationError,
    InvalidInstrumentError,
    InvalidInstrumentQuantityError,
    UnsupportedInstrumentCapabilityError,
)
from ..base.support.registry import DuplicateRegistrationError, RegistryLookupError

__all__ = [
    "AmbiguousContractSymbolError",
    "AssignmentMismatchError",
    "BrokenSettlementChainError",
    "ContractExpiredError",
    "ContractNotListedError",
    "DuplicateFuturesRegistrationError",
    "FuturesError",
    "FuturesHoldingError",
    "FuturesInstrumentError",
    "FuturesRegistryLookupError",
    "FuturesResolutionError",
    "FuturesSerialisationError",
    "FuturesValidationError",
    "IncompatibleOffsetError",
    "InvalidCascadeError",
    "InvalidFuturesContractError",
    "InvalidFuturesMaturityError",
    "InvalidFuturesPriceError",
    "InvalidFuturesQuantityError",
    "InvalidFuturesStrategyError",
    "InvalidMaturityError",
    "InvalidSeriesAdjustmentError",
    "InvalidSettlementCorrectionError",
    "InvalidTenderError",
    "InvalidTickError",
    "MissingSettlementPriceError",
    "OpenHoldingAfterExpiryError",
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


class DuplicateFuturesRegistrationError(FuturesValidationError, DuplicateRegistrationError):
    default_code = "FUT_DUPLICATE_REGISTRATION"


class FuturesRegistryLookupError(FuturesError, RegistryLookupError):
    default_code = "FUT_REGISTRY_LOOKUP"


class FuturesSerialisationError(InstrumentSerialisationError, FuturesError):
    default_code = "FUT_SERIALISATION"


class FuturesResolutionError(InstrumentResolutionError, FuturesError):
    """Resolution could not complete under the context's missing-data policy."""

    default_code = "FUT_RESOLUTION"


class InvalidMaturityError(InvalidFuturesMaturityError):
    """A maturity that cannot be read or is not a dated maturity."""

    default_code = "FUT_INVALID_MATURITY_TEXT"


class AmbiguousContractSymbolError(FuturesValidationError):
    """A symbol that could name more than one contract."""

    default_code = "FUT_AMBIGUOUS_SYMBOL"


class ContractNotListedError(FuturesValidationError):
    """A contract that is not listed (yet, or at all) when it is used."""

    default_code = "FUT_NOT_LISTED"


class ContractExpiredError(FuturesValidationError):
    """A contract used after it stopped trading."""

    default_code = "FUT_EXPIRED"


class InvalidTickError(InvalidFuturesPriceError):
    """A trade price off the contract's tick grid."""

    default_code = "FUT_INVALID_TICK"


class IncompatibleOffsetError(FuturesHoldingError):
    """Trades that may not offset (different contract, account or clearing house)."""

    default_code = "FUT_INCOMPATIBLE_OFFSET"


class InvalidTenderError(FuturesValidationError):
    """A delivery notice the rules or the holding do not allow."""

    default_code = "FUT_INVALID_TENDER"


class InvalidCascadeError(InvalidFuturesContractError):
    """A cascade map that leaves gaps, overlaps or changes the delivery rules."""

    default_code = "FUT_INVALID_CASCADE"


class InvalidSeriesAdjustmentError(InvalidFuturesPriceError):
    """A continuous-series adjustment that cannot be applied, such as a ratio over a non-positive price."""

    default_code = "FUT_INVALID_ADJUSTMENT"


class MissingSettlementPriceError(FuturesResolutionError):
    """A settlement price needed now has not been received."""

    default_code = "FUT_MISSING_SETTLEMENT"


class BrokenSettlementChainError(FuturesResolutionError):
    """A settlement chain whose prior and current prices do not join up."""

    default_code = "FUT_BROKEN_CHAIN"


class InvalidSettlementCorrectionError(FuturesResolutionError):
    """A correction that does not name a settled period, or repeats a version."""

    default_code = "FUT_INVALID_CORRECTION"


class OpenHoldingAfterExpiryError(FuturesResolutionError):
    """Contracts that remain after expiry processing completed."""

    default_code = "FUT_OPEN_AFTER_EXPIRY"


class AssignmentMismatchError(FuturesResolutionError):
    """Assignments that do not match the tenders or the long holdings."""

    default_code = "FUT_ASSIGNMENT_MISMATCH"
