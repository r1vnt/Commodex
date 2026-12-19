"""Explicit, source-preserving conversions shared by adapters and resolution."""
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal

from ...core.calendar.enums import IntervalBoundary
from ...core.calendar.types import UTCTimestamp
from ...core.units.types import PhysicalQuantity
from ..base.normalisation import _currency, _unit, normalise_price
from .enums import ObservationValueType
from .exceptions import (
    InvalidObservationTimestampError, InvalidObservationUnitError, ObservableIdentityError,
    ObservationTransformationError, _boundary,
)
from .identifiers import normalise_observable_id, validate_observable_id
from .transformations.types import TransformableObservation
from .transformations.unit_conversion import convert_observation_unit
from .types import Observation, ObservationSeries, ObservationWindow


@dataclass(frozen=True, slots=True)
class ObservationNormalisationResult:
    source: Observation
    observation: Observation
    applied_transformations: tuple[str, ...]


@_boundary(ObservableIdentityError)
def normalise_identifier(identifier):
    if not isinstance(identifier, str) or not validate_observable_id(identifier).is_valid:
        raise ValueError("Invalid observable identifier")
    return normalise_observable_id(identifier)


normalise_unit = _boundary(InvalidObservationUnitError)(_unit)
normalise_currency = _boundary(InvalidObservationUnitError)(_currency)


@_boundary(InvalidObservationTimestampError)
def normalise_timestamp(value):
    return value.value if isinstance(value, UTCTimestamp) else UTCTimestamp(value).value


@_boundary(InvalidObservationTimestampError)
def normalise_window(start, end, *, boundary=IntervalBoundary.LEFT_CLOSED, quantum=None):
    """Convert discrete endpoint conventions to half-open intervals in elapsed time."""
    boundary = IntervalBoundary(boundary)
    if boundary == IntervalBoundary.LEFT_CLOSED:
        return ObservationWindow(start=start, end=end)
    if isinstance(start, datetime):
        if not isinstance(quantum, timedelta) or quantum <= timedelta(0):
            raise ValueError("Timestamp boundary conversion needs a positive sampling quantum")
        if not isinstance(end, datetime):
            raise TypeError("Timestamp interval requires two instants")
        zones = (start.tzinfo, end.tzinfo)
        start, end = normalise_timestamp(start), normalise_timestamp(end)
    else:
        if quantum is not None and quantum != timedelta(days=1):
            raise ValueError("Date boundaries require one calendar day")
        quantum = timedelta(days=1)
    if boundary in (IntervalBoundary.OPEN, IntervalBoundary.RIGHT_CLOSED):
        start += quantum
    if boundary in (IntervalBoundary.CLOSED, IntervalBoundary.RIGHT_CLOSED):
        end += quantum
    if isinstance(start, datetime):
        start, end = start.astimezone(zones[0]), end.astimezone(zones[1])
    return ObservationWindow(start=start, end=end)


def _normalise(record, definition, req):
    return _convert(record, definition, req.required_unit or req.observable_reference.unit,
                    (req.required_currency, req.observable_reference.currency))


def _convert(record, definition, target, currencies):
    value = record.value
    if definition and value.value_type != definition.value_type:
        raise ValueError("Value type disagrees with definition")
    ref = record.observable_reference
    physical = value.value_type is ObservationValueType.QUANTITY
    unit = str(value.value.units) if physical else value.unit or ref.unit
    # Only a supplied currency or a matching quotation numerator can establish currency.
    expected_currency = next(filter(None, currencies), None)
    if definition:
        expected_currency = expected_currency or definition.currency
    if expected_currency and not (value.currency or ref.currency):
        if not unit or unit.split("/", 1)[0].strip() != expected_currency:
            raise ValueError("Missing source currency")
    currencies = {c.upper() for c in (
        value.currency, ref.currency, definition.currency if definition else None,
        *currencies,
    ) if c}
    if len(currencies) > 1:
        raise ValueError("Currency mismatch requires an explicit conversion")
    currency = next(iter(currencies), None)
    expected = definition.unit if definition else None
    target = target or expected
    if unit is None and target is not None:
        raise ValueError("Missing source unit")
    steps = []
    for dest in dict.fromkeys((expected, target)):
        if not dest or dest == unit:
            continue
        data = value.value
        if physical:
            converted = data.quantity.to(dest)
            value = replace(value, value=PhysicalQuantity(converted, commodity_id=data.commodity_id,
                                                           location=data.location))
        elif normalise_unit(unit) == normalise_unit(dest):
            value = replace(value, unit=dest)
        elif isinstance(data, (Decimal, tuple)):
            def convert(amount):
                item = TransformableObservation(observation_id=str(record.observation_id), value=amount,
                                                unit=unit, currency=currency)
                return convert_observation_unit(item, target_unit=dest).value
            amounts = tuple(map(convert, data)) if isinstance(data, tuple) else convert(data)
            value = replace(value, value=amounts, unit=dest)
        else:
            raise ValueError("No lossless conversion for this payload")
        steps.append(f"unit:{unit}->{dest}")
        unit = dest
    if currency != value.currency or (not physical and unit != value.unit):
        value = replace(value, currency=currency, unit=None if physical else unit)
    # Core quantities compare equal across equivalent units. Keep the requested representation.
    return (record if value is record.value else replace(record, value=value)), tuple(steps)


@_boundary(ObservationTransformationError)
def normalise_with_provenance(record, *, target_unit=None, price_scale=None, definition=None):
    if not isinstance(record, Observation) or record.value is None:
        raise ValueError("Normalisation requires a supplied observation value")
    source = record
    ref, value = record.observable_reference, record.value
    identifier = normalise_identifier(record.observable_id)
    if definition and normalise_identifier(definition.observable_id) != identifier:
        raise ValueError("Observable identity mismatch")
    steps = []
    if identifier != record.observable_id:
        steps.append("identifier")
    unit = str(value.value.units) if value.value_type == ObservationValueType.QUANTITY else value.unit or ref.unit
    currency = value.currency or ref.currency
    if price_scale is not None:
        if not isinstance(value.value, Decimal):
            raise TypeError("Quotation scaling requires a decimal value")
        quote, major = price_scale.quote_currency, price_scale.major_currency
        if quote and any(c and c.upper() not in (quote.upper(), major.upper())
                         for c in (value.currency, ref.currency)):
            raise ValueError("Conflicting quotation currency")
        if quote and unit and unit.partition("/")[0].strip() == quote:
            unit = major + unit[len(quote):]
        currency = major or currency
        value = replace(value, value=normalise_price(value.value, price_scale),
                        currency=currency, unit=unit)
        ref = replace(ref, currency=currency, unit=unit)
        steps.append(f"scale:{price_scale.scale_label}")
    currency = normalise_currency(currency) if currency else None
    if ref.unit and unit and ref.unit != unit and normalise_unit(ref.unit) != normalise_unit(unit):
        raise InvalidObservationUnitError("Conflicting reference and value units")
    target = target_unit or (definition.unit if definition else None) or unit
    if target:
        target = normalise_unit(target)
    record, conversions = _convert(replace(record, observable_reference=ref, value=value),
                                   definition, target, (currency,))
    ref = replace(ref, observation_id=identifier, unit=target, currency=record.value.currency)
    return ObservationNormalisationResult(source, replace(record, observable_reference=ref),
                                          tuple(steps) + conversions)


def normalise_observation(record, **options):
    return normalise_with_provenance(record, **options).observation


def normalise_series(series: ObservationSeries, **options):
    items = tuple(normalise_observation(item, **options) for item in series.observations)
    return replace(series, observations=items,
                   observable_reference=items[0].observable_reference if items else series.observable_reference)


class ObservationNormaliser:
    def normalise(self, observation, *, context=None, **options):
        return normalise_observation(observation, **options)
