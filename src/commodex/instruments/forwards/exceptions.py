"""Forward errors (section 27.2).

Every forward error derives from :class:`ForwardInstrumentError` (``ForwardError``
is the same class) and keeps the Base error codes and redacted diagnostics.
Where a shared Base error already means the same thing, the forward error
also derives from it, so callers catching the instrument-wide class still
catch the forward one: an invalid quantity is an
``InvalidInstrumentQuantityError``, an incompatible leg an
``IncompatibleInstrumentLegError``, and so on.

The tree follows the distinctions in section 27.1:

* invalid contracts are ``ForwardValidationError``;
* missing information (market data, specifications, references, schedules)
  and unresolved future events are ``MissingForwardInputError``, a
  resolution error, never a validation error: a forward awaiting a fixing
  is not invalid;
* reported non-performance is ``ForwardNonPerformanceError``;
* unsupported functionality is ``UnsupportedForwardFunctionalityError``;
* contradictory external records are ``ConflictingForwardRecordError``.

Each class declares its ``issue_kind`` (one of the six above) and the
validation ``category`` it normally belongs to, which
:mod:`.validation` uses to turn a raised error into a report entry.
"""

from __future__ import annotations

from typing import ClassVar

from ..base.support.registry import DuplicateRegistrationError
from ..base.exceptions import (
    IncompatibleInstrumentLegError,
    InstrumentError,
    InstrumentIdentityConflictError,
    InstrumentResolutionError,
    InstrumentSerialisationError,
    InstrumentSettlementError,
    InstrumentValidationError,
    InvalidInstrumentError,
    InvalidInstrumentQuantityError,
    UnresolvedInstrumentReferenceError,
    UnsupportedInstrumentCapabilityError,
)

INVALID = "invalid"
INCOMPLETE_MARKET_DATA = "incomplete_market_data"
UNRESOLVED_EVENT = "unresolved_event"
NON_PERFORMANCE = "non_performance"
UNSUPPORTED = "unsupported"
CONFLICTING_RECORD = "conflicting_record"


class ForwardError(InstrumentError):
    default_code = "FWD_ERROR"
    issue_kind: ClassVar[str] = INVALID
    category: ClassVar[str] = "structural"


ForwardInstrumentError = ForwardError


# --- Invalid contracts -------------------------------------------------------------------------------------------

class ForwardValidationError(InstrumentValidationError, ForwardError):
    default_code = "FWD_VALIDATION"


class InvalidForwardContractError(ForwardValidationError, InvalidInstrumentError):
    default_code = "FWD_INVALID_CONTRACT"


class InvalidForwardPriceError(ForwardValidationError):
    default_code = "FWD_INVALID_PRICE"
    category = "pricing"


class InvalidForwardQuantityError(ForwardValidationError, InvalidInstrumentQuantityError):
    default_code = "FWD_INVALID_QUANTITY"
    category = "quantity"


class InvalidForwardPeriodError(ForwardValidationError):
    default_code = "FWD_INVALID_PERIOD"
    category = "temporal"


class InvalidForwardSettlementError(ForwardValidationError, InstrumentSettlementError):
    default_code = "FWD_INVALID_SETTLEMENT"
    category = "settlement"


class InvalidForwardDeliveryError(ForwardValidationError):
    default_code = "FWD_INVALID_DELIVERY"
    category = "specification"


class ForwardQuantityToleranceError(InvalidForwardQuantityError):
    default_code = "FWD_QUANTITY_TOLERANCE"


class ForwardAllocationError(InvalidForwardQuantityError):
    default_code = "FWD_ALLOCATION"


class InvalidForwardElectionError(ForwardValidationError):
    default_code = "FWD_INVALID_ELECTION"
    category = "flexibility"


class InvalidNominationError(InvalidForwardDeliveryError):
    default_code = "FWD_INVALID_NOMINATION"
    category = "flexibility"


class FlexibilityConstraintError(ForwardValidationError):
    default_code = "FWD_FLEXIBILITY_CONSTRAINT"
    category = "flexibility"


class IncompatibleForwardLegError(ForwardValidationError, IncompatibleInstrumentLegError):
    default_code = "FWD_INCOMPATIBLE_LEG"
    category = "composition"


class InvalidForwardStripError(ForwardValidationError):
    default_code = "FWD_INVALID_STRIP"
    category = "composition"


class OverlappingDeliveryPeriodError(InvalidForwardStripError):
    default_code = "FWD_OVERLAPPING_PERIOD"


class IncompatibleBasisReferenceError(InvalidForwardPriceError):
    default_code = "FWD_INCOMPATIBLE_BASIS"


class InvalidForwardAmendmentError(ForwardValidationError):
    default_code = "FWD_INVALID_AMENDMENT"
    category = "lifecycle"


class InvalidForwardTerminationError(ForwardValidationError):
    default_code = "FWD_INVALID_TERMINATION"
    category = "lifecycle"


class DuplicateForwardRegistrationError(ForwardValidationError, InstrumentIdentityConflictError,
                                        DuplicateRegistrationError):
    """An entry with the same key, or a clashing alias, already exists."""

    default_code = "FWD_DUPLICATE_REGISTRATION"


# --- Missing information and unresolved future events ---------------------------------------------------------------

class ForwardResolutionError(InstrumentResolutionError, ForwardError):
    default_code = "FWD_RESOLUTION"


class MissingForwardInputError(ForwardResolutionError):
    default_code = "FWD_MISSING_INPUT"
    issue_kind = UNRESOLVED_EVENT


class MissingForwardSpecificationError(MissingForwardInputError):
    default_code = "FWD_MISSING_SPECIFICATION"
    issue_kind = INCOMPLETE_MARKET_DATA
    category = "specification"


class MissingForwardFixingError(MissingForwardInputError):
    default_code = "FWD_MISSING_FIXING"
    issue_kind = INCOMPLETE_MARKET_DATA
    category = "pricing"


class MissingForwardReferenceError(MissingForwardInputError, UnresolvedInstrumentReferenceError):
    default_code = "FWD_MISSING_REFERENCE"
    issue_kind = INCOMPLETE_MARKET_DATA


class MissingDeliveryScheduleError(MissingForwardInputError):
    default_code = "FWD_MISSING_SCHEDULE"
    category = "temporal"


class UnresolvedForwardError(MissingForwardInputError):
    """Resolution is incomplete because future events have not happened yet."""

    default_code = "FWD_UNRESOLVED"


# --- Non-performance, unsupported functionality, conflicting records ---------------------------------------------

class ForwardNonPerformanceError(ForwardResolutionError):
    """A supplied record shows a party failing a contractual obligation."""

    default_code = "FWD_NON_PERFORMANCE"
    issue_kind = NON_PERFORMANCE
    category = "settlement"


class UnsupportedForwardFunctionalityError(ForwardError, UnsupportedInstrumentCapabilityError):
    default_code = "FWD_UNSUPPORTED"
    issue_kind = UNSUPPORTED


class UnsupportedForwardTypeError(UnsupportedForwardFunctionalityError):
    default_code = "FWD_UNSUPPORTED_TYPE"


class UnsupportedForwardConventionError(UnsupportedForwardFunctionalityError):
    default_code = "FWD_UNSUPPORTED_CONVENTION"
    category = "historical"


class ConflictingForwardRecordError(ForwardResolutionError):
    """External records (deliveries, nominations, trades, confirmations) contradict each other."""

    default_code = "FWD_CONFLICTING_RECORD"
    issue_kind = CONFLICTING_RECORD


class ForwardSerialisationError(InstrumentSerialisationError, ForwardError):
    default_code = "FWD_SERIALISATION"


__all__ = [
    "ConflictingForwardRecordError",
    "DuplicateForwardRegistrationError",
    "FlexibilityConstraintError",
    "ForwardAllocationError",
    "ForwardError",
    "ForwardInstrumentError",
    "ForwardNonPerformanceError",
    "ForwardQuantityToleranceError",
    "ForwardResolutionError",
    "ForwardSerialisationError",
    "ForwardValidationError",
    "IncompatibleBasisReferenceError",
    "IncompatibleForwardLegError",
    "InvalidForwardAmendmentError",
    "InvalidForwardContractError",
    "InvalidForwardDeliveryError",
    "InvalidForwardElectionError",
    "InvalidForwardPeriodError",
    "InvalidForwardPriceError",
    "InvalidForwardQuantityError",
    "InvalidForwardSettlementError",
    "InvalidForwardStripError",
    "InvalidForwardTerminationError",
    "InvalidNominationError",
    "MissingDeliveryScheduleError",
    "MissingForwardFixingError",
    "MissingForwardInputError",
    "MissingForwardReferenceError",
    "MissingForwardSpecificationError",
    "OverlappingDeliveryPeriodError",
    "UnresolvedForwardError",
    "UnsupportedForwardConventionError",
    "UnsupportedForwardFunctionalityError",
    "UnsupportedForwardTypeError",
]
