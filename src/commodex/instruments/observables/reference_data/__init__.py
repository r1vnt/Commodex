"""Portable 1.0.0 documents. Install commodex[schemas] for offline validation.

These documents are separate from the canonical persistence codec. Extensions
are namespaced annotations. Typed import requires callers to handle them first.
"""
import json
from datetime import date
from functools import lru_cache
from importlib.resources import files

from ....core.conventions.types import EffectivePeriod
from ..adapters.json import _loads
from ..adapters.mapping import parse_observation_record, _key
from ..exceptions import ObservationValidationError, _boundary
from ..requirements import ObservationRequirement, validate_requirement
from ..types import ObservableDefinition, ObservableReference
from ..validation import validate_definition, validate_observation

__all__ = ("get_schema", "validate_document", "load_observation", "load_definition",
           "load_requirement", "register_definitions")


@lru_cache(maxsize=1)
def _schemas():
    return {f.name.removesuffix(".schema.json"): json.loads(f.read_text(encoding="utf-8"))
            for f in files(__package__).joinpath("schemas").iterdir() if f.name.endswith(".schema.json")}


def get_schema(name):
    from copy import deepcopy
    return deepcopy(_schemas()[name])


@lru_cache(maxsize=1)
def _validators():
    from jsonschema import Draft202012Validator, FormatChecker
    from referencing import Registry, Resource

    # Only packaged references are available. Never retrieve a URI from a document.
    schemas = _schemas()
    registry = Registry().with_resources(
        (schema["$id"], Resource.from_contents(schema)) for schema in schemas.values())
    checker = FormatChecker()
    return {name: Draft202012Validator(schema, registry=registry, format_checker=checker)
            for name, schema in schemas.items()}


@_boundary(ObservationValidationError)
def validate_document(document, schema="observation"):
    """Validate a mapping or JSON text. Return the original fields for extension handling."""
    data = _loads(document) if isinstance(document, (str, bytes)) else document
    error = next(_validators()[schema].iter_errors(data), None)
    if error:
        raise ObservationValidationError(error.message, field_path=error.json_path) from error
    return data


def _body(document, schema):
    data = dict(validate_document(document, schema))
    data.pop("schema_version")
    if data.pop("extensions", None):
        raise ObservationValidationError("Handle extensions explicitly before typed import")
    return data


def _reference(fields):
    data = dict(fields)
    data["version"] = data.pop("definition_version", None)
    return ObservableReference(**data)


def _occurrence(fields):
    data = dict(fields)
    if "reference_date" in data:
        data["observation_date"] = data.pop("reference_date")
    if "interval_start" in data:
        data["window"] = {"start": data.pop("interval_start"), "end": data.pop("interval_end")}
    return _key(data)


def _value(fields):
    tag, amount = fields["type"], fields["amount"]
    if tag == "record":
        amount = {k: _value(v) for k, v in amount.items()}
    elif tag == "time_series":
        from ..types import ObservationSeries
        series = _body(amount, "observation_series")
        amount = ObservationSeries(observable_reference=_reference(series["observable_reference"]),
                                   observations=tuple(map(load_observation, series["observations"])))
    spec = {k: v for k, v in fields.items() if k not in ("type", "amount")}
    return dict(spec, value_type=tag, value=amount)


def _linked(document, schema):
    data = _body(document, schema)
    data["observable_reference"] = _reference(data["observable_reference"])
    data["observation_key"] = _occurrence(data["observation_key"])
    return data


@_boundary(ObservationValidationError)
def load_observation(document, *, schema="observation"):
    data = _linked(document, schema)
    if data["value"] is not None:
        data["value"] = _value(data["value"])
        if "measurement_basis" in data:
            data["value"]["basis"] = data.pop("measurement_basis")
    if "provenance" in data:
        provenance = dict(data["provenance"])
        provenance.setdefault("source_id", provenance.get("provider_id"))
        data["provenance"] = provenance
    record = parse_observation_record(data)
    validate_observation(record, raise_on_error=True)
    return record


@_boundary(ObservationValidationError)
def load_definition(document):
    data = _body(document, "observable")
    data["version"] = data.pop("definition_version")
    if "effective_from" in data or "effective_to" in data:
        data["effective_period"] = EffectivePeriod(*(
            date.fromisoformat(data.pop(name)) if name in data else None
            for name in ("effective_from", "effective_to")))
    definition = ObservableDefinition(**data)
    validate_definition(definition, raise_on_error=True)
    return definition


@_boundary(ObservationValidationError)
def load_requirement(document):
    requirement = ObservationRequirement(**_linked(document, "observation_requirement"))
    report = validate_requirement(requirement)
    if not report.is_valid:
        raise ObservationValidationError("; ".join(e.message for e in report.errors))
    return requirement


def register_definitions(registry, documents):
    """Validate the complete batch before the registry's atomic commit."""
    return registry.register_observables(tuple(map(load_definition, documents)))
