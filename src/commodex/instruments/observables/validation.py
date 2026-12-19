"""Offline checks for reusable definitions and supplied records.

Constructors enforce structural invariants. Eligibility for a contractual
occurrence is delegated to resolution with only the supplied candidate.
"""
from dataclasses import dataclass, replace
from datetime import datetime

from .exceptions import (
    InvalidObservationValueError, IncompatibleObservationError,
    ObservableError, ObservationNotYetAvailableError, ObservationValidationError, _boundary,
)
from .normalisation import (
    normalise_currency, normalise_identifier, normalise_unit, normalise_observation,
)
from .requirements import validate_requirement
from .resolution import _contract, _known, resolve_observation, ResolutionPolicy
from .types import (
    ObservableDefinition, Observation, ObservationContext, ObservationSeries,
    ObservationValue, ObservationPerspective, ObservationQualityStatus,
)


@dataclass(frozen=True, slots=True)
class ObservationValidationResult:
    errors: tuple[ObservableError, ...] = ()

    @property
    def is_valid(self):
        return not self.errors

    def raise_for_errors(self):
        if self.errors:
            raise self.errors[0]


def _report(check, *args, raise_on_error):
    try:
        check(*args)
    except ObservableError as exc:
        if raise_on_error:
            raise
        return ObservationValidationResult((exc,))
    return ObservationValidationResult()


def _dimensions(unit, currency):
    if unit:
        normalise_unit(unit)
    if currency:
        code = normalise_currency(currency)
        if unit and "/" in unit:
            numerator = unit.partition("/")[0].strip()
            if numerator.isupper() and len(numerator) == 3 and numerator != code:
                raise IncompatibleObservationError("Quotation currency does not match unit")


@_boundary(ObservationValidationError)
def _definition(definition):
    if not isinstance(definition, ObservableDefinition):
        raise TypeError("Expected an observable definition")
    normalise_identifier(definition.observable_id)
    _dimensions(definition.unit, definition.currency)


def validate_definition(definition, *, raise_on_error=False):
    return _report(_definition, definition, raise_on_error=raise_on_error)


@_boundary(InvalidObservationValueError)
def _value(value):
    if not isinstance(value, ObservationValue):
        raise TypeError("Expected a tagged observation value")
    _dimensions(value.unit, value.currency)
    if value.value_type == "record":
        for item in value.value.values():
            _value(item)


def validate_value(value, *, raise_on_error=False):
    return _report(_value, value, raise_on_error=raise_on_error)


@_boundary(ObservationValidationError)
def _check(record, definition, requirement, context):
    if not isinstance(record, Observation) or not isinstance(context, ObservationContext):
        raise TypeError("Expected an observation and observation context")
    identity = normalise_identifier(record.observable_id)
    ref = record.observable_reference
    _dimensions(ref.unit, ref.currency)
    if record.value is not None:
        _value(record.value)
    if record.quality and record.quality.status == ObservationQualityStatus.INVALID:
        raise InvalidObservationValueError("Invalid observation quality")
    if context.as_of and (_known(record) is None or _known(record) > context.as_of):
        raise ObservationNotYetAvailableError("Observation not known at cutoff",
                                              observation_id=record.observation_id)
    pin = context.pinned_versions.get(identity)
    if pin and ref.version != pin:
        raise IncompatibleObservationError("Pinned definition version mismatch")
    if definition is not None:
        _definition(definition)
        if (identity != normalise_identifier(definition.observable_id)
                or definition.version and definition.version != ref.version):
            raise IncompatibleObservationError("Definition identity or version mismatch")
        if definition.methodology_reference and definition.methodology_reference != record.methodology_reference:
            raise IncompatibleObservationError("Methodology mismatch")
        day = context.effective_date or record.observation_key.start
        if definition.effective_period and not definition.effective_period.contains(
                day.date() if isinstance(day, datetime) else day):
            raise IncompatibleObservationError("Definition outside effective period")
    if record.value is not None:
        normalise_observation(record, definition=definition)
    if requirement is not None:
        req = _contract(requirement)
        if record.observation_key not in req.effective_keys:
            raise IncompatibleObservationError("Unexpected observation key")
        if req.observation_key is None:
            req = replace(req, observation_key=record.observation_key, observation_keys=())
        policy = ResolutionPolicy.SCENARIO if context.perspective == ObservationPerspective.SCENARIO else None
        resolve_observation(req, observations=(record,), context=context, policy=policy, raise_on_error=True)


def validate_observation(observation, *, definition=None, requirement=None,
                         context=None, raise_on_error=False):
    return _report(_check, observation, definition, requirement, context or ObservationContext(),
                   raise_on_error=raise_on_error)


def validate_observations(records, **options):
    return ObservationValidationResult(tuple(
        error for record in records for error in validate_observation(record, **options).errors))


def validate_series(series, **options):
    if not isinstance(series, ObservationSeries):
        result = ObservationValidationResult((ObservationValidationError("Expected an observation series"),))
        if options.get("raise_on_error"):
            result.raise_for_errors()
        return result
    return validate_observations(series.observations, **options)


class ObservationValidator:
    def validate(self, observation, *, context=None, **options):
        if isinstance(observation, ObservationSeries):
            return validate_series(observation, context=context, **options)
        if isinstance(observation, (tuple, list)):
            return validate_observations(observation, context=context, **options)
        return validate_observation(observation, context=context, **options)
