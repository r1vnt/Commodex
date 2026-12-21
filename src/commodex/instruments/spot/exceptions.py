"""Structured errors for spot contracts and external inputs."""

from ..base.exceptions import InstrumentError, InstrumentResolutionError, InstrumentValidationError


class SpotError(InstrumentError):
    default_code = "SPOT_ERROR"


class SpotValidationError(InstrumentValidationError, SpotError):
    default_code = "SPOT_VAL_INVALID"


class SpotResolutionError(InstrumentResolutionError, SpotError):
    default_code = "SPOT_RES_ERROR"


class MissingSpotInputError(SpotResolutionError):
    default_code = "SPOT_RES_MISSING"
