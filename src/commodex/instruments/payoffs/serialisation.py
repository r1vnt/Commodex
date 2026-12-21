"""Versioned payoff records with closed type tags and Calendar's scalar codec."""
from collections.abc import Mapping
from dataclasses import fields
from functools import wraps
import json

from ...core.calendar import serialisation as calendar
from ..observables import serialisation as observations
from . import types as t
from .exceptions import PayoffSerialisationError
from .expressions.base import ExpressionNode
from .expressions.serialisation import deserialise_expression, serialise_expression
from .references import ExpressionReference, ImplementationReference

SCHEMA_VERSION = "1.0.0"
_RECORDS = {cls.__name__: cls for cls in (
    t.PayoffDefinition, t.PayoffMetadata, t.PayoffVariable, t.PayoffExpression, t.PayoffCondition,
    t.PayoffDependency, t.PayoffConstraint, t.PayoffComponent, t.PayoffLeg, t.PayoffAdjustment,
    t.PayoffReference, t.PayoffRequirement, t.ObservationRequirement, t.BasePayoffRequirement,
    t.InstrumentConstraint, t.PayoffState, t.PayoffResult, t.PayoffEvaluationTrace, t.PayoffSnapshot,
    t.PayoffNumericalPolicy, ExpressionReference, ImplementationReference,
)}


def _boundary(fn):
    @wraps(fn)
    def checked(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except PayoffSerialisationError:
            raise
        except Exception as exc:
            raise PayoffSerialisationError(f"Invalid payoff document in {fn.__name__}") from exc
    return checked


def _pack(value):
    if isinstance(value, ExpressionNode):
        return ("ast", json.dumps(serialise_expression(value), sort_keys=True))
    name = type(value).__name__
    if _RECORDS.get(name) is type(value):
        return ("payoff", name, {f.name: _pack(getattr(value, f.name)) for f in fields(value) if f.init})
    if isinstance(value, Mapping):
        if not all(isinstance(k, str) for k in value):
            raise TypeError("Expected string keys")
        return {str(k): _pack(v) for k, v in sorted(value.items())}
    if isinstance(value, (tuple, list)):
        return ("items", tuple(map(_pack, value)))
    if isinstance(value, frozenset):
        return ("set", tuple(sorted(map(_pack, value), key=repr)))
    return observations._pack(value)


def _unpack(value):
    if isinstance(value, Mapping):
        return {k: _unpack(v) for k, v in value.items()}
    if isinstance(value, tuple):
        match value:
            case ("ast", raw):
                return deserialise_expression(json.loads(raw))
            case ("items", items):
                return tuple(map(_unpack, items))
            case ("set", items):
                return frozenset(map(_unpack, items))
            case ("payoff", name, body):
                cls = _RECORDS[name]
                if set(body) != {f.name for f in fields(cls) if f.init}:
                    raise ValueError("Incorrect record fields")
                return cls(**_unpack(body))
    return observations._unpack(value)


@_boundary
def to_dict(value):
    if not isinstance(value, ExpressionNode) and _RECORDS.get(type(value).__name__) is not type(value):
        raise TypeError("Unregistered payoff record")
    return {"schema_version": SCHEMA_VERSION, "document": calendar.to_dict(_pack(value))}


@_boundary
def from_dict(payload):
    if set(payload) != {"schema_version", "document"} or payload["schema_version"] != SCHEMA_VERSION:
        raise ValueError("Unknown payoff schema")
    value = _unpack(calendar.from_dict(payload["document"]))
    if not isinstance(value, ExpressionNode) and _RECORDS.get(type(value).__name__) is not type(value):
        raise TypeError("Unexpected document root")
    return value


def to_json(value):
    return json.dumps(to_dict(value), sort_keys=True, separators=(",", ":"), allow_nan=False)


@_boundary
def from_json(text):
    if len(text) > 10_485_760:
        raise ValueError("Document too large")

    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError("Duplicate field")
        return dict(pairs)

    return from_dict(json.loads(text, object_pairs_hook=unique))


def to_bytes(value):
    return to_json(value).encode("utf-8")


def from_bytes(raw):
    return from_json(raw)


def serialise_payoff(definition):
    if not isinstance(definition, t.PayoffDefinition):
        raise PayoffSerialisationError("Expected PayoffDefinition")
    return to_dict(definition)


def deserialise_payoff(payload):
    value = from_dict(payload)
    if not isinstance(value, t.PayoffDefinition):
        raise PayoffSerialisationError("Expected PayoffDefinition")
    return value


class PayoffCodec:
    encode = staticmethod(to_dict)
    decode = staticmethod(from_dict)
