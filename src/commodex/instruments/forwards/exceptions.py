"""Forward errors retain Base exception handling and diagnostics."""

from ..base.exceptions import InstrumentError, InstrumentResolutionError, InstrumentValidationError


class ForwardError(InstrumentError):
    default_code = "FWD_ERROR"


class ForwardValidationError(InstrumentValidationError, ForwardError):
    default_code = "FWD_VALIDATION"


class ForwardResolutionError(InstrumentResolutionError, ForwardError):
    default_code = "FWD_RESOLUTION"


class MissingForwardInputError(ForwardResolutionError):
    default_code = "FWD_MISSING_INPUT"
