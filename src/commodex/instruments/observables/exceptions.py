"""Structured observable failures with redacted diagnostics and chained causes."""

from functools import wraps

from pint.errors import PintError

from ...core.calendar.exceptions import CommodityCalendarError
from ...core.conventions.exceptions import CommodexError, sanitize_context
from ...core.units.exceptions import CommodityUnitError


class ObservableError(CommodexError, ValueError):
    default_code = "OBS_ERROR"

    def __init__(self, message, *, code=None, observable_id=None, observation_id=None,
                 requirement_id=None, provider_id=None, field_path=None, context=None, cause=None):
        super().__init__(str(message))
        self.message = str(message)
        self.code = code or self.default_code
        self.observable_id = observable_id
        self.observation_id = observation_id
        self.requirement_id = requirement_id
        self.provider_id = provider_id
        self.field_path = field_path
        self.context = sanitize_context(context)
        if cause is not None:
            self.__cause__ = cause

    @property
    def error_code(self):
        return self.code

    @property
    def underlying_exception(self):
        return self.__cause__

    def to_dict(self):
        return sanitize_context({
            "error_type": type(self).__name__, "message": self.message, "code": self.code,
            "observable_id": self.observable_id, "observation_id": self.observation_id,
            "requirement_id": self.requirement_id, "provider_id": self.provider_id,
            "field_path": self.field_path, "context": self.context,
        })


class ObservableDefinitionError(ObservableError):
    default_code = "OBS_DEFINITION"


class ObservableIdentityError(ObservableError):
    default_code = "OBS_IDENTITY"


class ObservableReferenceError(ObservableError):
    default_code = "OBS_REFERENCE"


class UnknownObservableError(ObservableReferenceError, KeyError):
    default_code = "OBS_UNKNOWN"


class ObservationValidationError(ObservableError):
    default_code = "OBS_VALIDATION"


class ObservationTemporalError(ObservableError):
    default_code = "OBS_TEMPORAL"


class ObservationResolutionError(ObservableError):
    default_code = "OBS_RESOLUTION"

    def __init__(self, message, *, result=None, **kwargs):
        if result is None and hasattr(message, "diagnostics"):
            result = message
            message = f"{result.requirement_id}: " + "; ".join(result.diagnostics)
        self.result = result
        if result is not None:
            kwargs.setdefault("requirement_id", result.requirement_id)
            kwargs.setdefault("observable_id", result.observable_reference.observation_id)
        super().__init__(message, **kwargs)


class ObservationProviderError(ObservableError):
    default_code = "OBS_PROVIDER"


class ObservationCoverageError(ObservableError):
    default_code = "OBS_COVERAGE"


class ObservationQualityError(ObservableError):
    default_code = "OBS_QUALITY"


class ObservationRevisionError(ObservableError):
    default_code = "OBS_REVISION"


class ObservationAlignmentError(ObservableError):
    default_code = "OBS_ALIGNMENT"


class ObservationAggregationError(ObservableError):
    default_code = "OBS_AGGREGATION"


class ObservationTransformationError(ObservableError):
    default_code = "OBS_TRANSFORMATION"


class DerivedObservableError(ObservableError):
    default_code = "OBS_DERIVED_OBSERVABLE"


class CircularObservableDependencyError(ObservableError):
    default_code = "OBS_CIRCULAR_OBSERVABLE_DEPENDENCY"


class ObservationPathError(ObservableError):
    default_code = "OBS_PATH"


class ObservationSnapshotError(ObservableError):
    default_code = "OBS_SNAPSHOT"


class ObservableSerialisationError(ObservableError):
    default_code = "OBS_SERIALISATION"


class InvalidObservationValueError(ObservationValidationError):
    default_code = "OBS_INVALID_OBSERVATION_VALUE"


class InvalidObservationUnitError(ObservationValidationError):
    default_code = "OBS_INVALID_OBSERVATION_UNIT"


class IncompatibleObservationError(ObservationValidationError):
    default_code = "OBS_INCOMPATIBLE_OBSERVATION"


class InvalidObservationTimestampError(ObservationTemporalError):
    default_code = "OBS_INVALID_OBSERVATION_TIMESTAMP"


class ObservationNotYetAvailableError(ObservationTemporalError):
    default_code = "OBS_NOT_YET_AVAILABLE"


class MissingObservationError(ObservationResolutionError):
    default_code = "OBS_MISSING_OBSERVATION"


class AmbiguousObservationError(ObservationResolutionError):
    default_code = "OBS_AMBIGUOUS_OBSERVATION"


class IneligibleObservationError(ObservationResolutionError):
    default_code = "OBS_INELIGIBLE_OBSERVATION"


def _boundary(error):
    """Translate external and Core validation errors once at a public boundary."""
    def decorate(fn):
        @wraps(fn)
        def call(*args, **kwargs):
            try:
                return fn(*args, **kwargs)
            except ObservableError as exc:
                if error is ObservableSerialisationError and not isinstance(exc, error):
                    raise error(str(exc)) from exc
                raise
            except (CommodexError, CommodityCalendarError, CommodityUnitError, PintError,
                    ValueError, TypeError, LookupError, ArithmeticError, RecursionError) as exc:
                obj = args[0] if args else None
                raise error(str(exc), observable_id=getattr(obj, "observable_id", None),
                            observation_id=getattr(obj, "observation_id", None),
                            context={"source_type": type(exc).__name__,
                                     "source_code": getattr(exc, "code", None)}) from exc
        return call
    return decorate


__all__ = ("CommodexError", "ObservableError",
           "ObservableDefinitionError",
           "ObservableIdentityError",
           "ObservableReferenceError",
           "UnknownObservableError",
           "ObservationValidationError",
           "ObservationTemporalError",
           "ObservationResolutionError",
           "ObservationProviderError",
           "ObservationCoverageError",
           "ObservationQualityError",
           "ObservationRevisionError",
           "ObservationAlignmentError",
           "ObservationAggregationError",
           "ObservationTransformationError",
           "DerivedObservableError",
           "CircularObservableDependencyError",
           "ObservationPathError",
           "ObservationSnapshotError",
           "ObservableSerialisationError",
           "InvalidObservationValueError",
           "InvalidObservationUnitError",
           "IncompatibleObservationError",
           "InvalidObservationTimestampError",
           "ObservationNotYetAvailableError",
           "MissingObservationError",
           "AmbiguousObservationError",
           "IneligibleObservationError",
           )
