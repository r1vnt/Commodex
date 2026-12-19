"""Versioned, allowlisted interchange backed by Calendar and Units codecs.

Version 1 wraps a Calendar document. Version 0 is an explicitly tagged flat
adapter record or an array of such records for a single series.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from datetime import date, datetime
from decimal import Decimal
from fractions import Fraction

from ...core.calendar import serialisation as calendar_codec
from ...core.calendar.lifecycle.types import EventReference
from ...core.calendar.types import DateRange, TimeInterval, UTCTimestamp
from ...core.conventions.types import EffectivePeriod
from ...core.units.registry import quantity_from_dict, quantity_to_dict
from ...core.units.types import PhysicalQuantity
from ..lifecycle.types import LifecycleEventId
from ..specifications.types import SpecificationReference
from . import types as t
from .derived.types import (
    DerivationProvenance, DerivedInputValue, DerivedObservableDefinition, DerivedObservation,
)
from .exceptions import ObservableSerialisationError, _boundary

SCHEMA_VERSION = "1"
_RECORDS = {cls.__name__: cls for cls in (
    t.ObservableDefinition, t.ObservableReference, t.ObservationReference, t.Observation,
    t.ObservationKey, t.ObservationWindow, t.ObservationSchedule, t.ObservationValue,
    t.ObservationMetadata, t.ObservationQuality, t.ObservationProvenance, t.ObservationSeries,
    t.ObservationRevision, t.ObservationSnapshot, t.ObservationFingerprint, t.ObservationDependency,
    t.CommodityReference, t.InstrumentReference, t.LocationReference, t.CalendarReference,
    t.GradeReference, SpecificationReference, EffectivePeriod, EventReference,
    DerivedInputValue, DerivationProvenance, DerivedObservableDefinition, DerivedObservation,
)}
_codec_errors = _boundary(ObservableSerialisationError)


def _pack(item):
    if isinstance(item, PhysicalQuantity):
        return ("quantity", quantity_to_dict(item.quantity), item.location, item.commodity_id)
    if isinstance(item, LifecycleEventId):
        return ("event_id", str(item))
    if isinstance(item, str):
        return str(item)
    if isinstance(item, (DateRange, TimeInterval, UTCTimestamp)):
        return item
    if is_dataclass(item) and _RECORDS.get(type(item).__name__) is type(item):
        return ("record", type(item).__name__, {f.name: _pack(getattr(item, f.name)) for f in fields(item)})
    if isinstance(item, Mapping):
        if not all(isinstance(key, str) for key in item):
            raise TypeError("Only string field names are supported")
        return {str(k): _pack(v) for k, v in item.items()}
    if isinstance(item, (tuple, list)):
        return ("sequence", tuple(_pack(v) for v in item))
    if item is None or isinstance(item, (date, datetime, bool, int, Decimal, Fraction, float)):
        return item
    raise TypeError(f"Unsupported observable type {type(item).__name__}")


def _unpack(item):
    if isinstance(item, Mapping):
        return {k: _unpack(v) for k, v in item.items()}
    if isinstance(item, tuple):
        match item:
            case ("quantity", payload, location, commodity):
                return PhysicalQuantity(quantity_from_dict(dict(payload)), location=location, commodity_id=commodity)
            case ("event_id", identity):
                return LifecycleEventId(identity)
            case ("sequence", values):
                return tuple(_unpack(v) for v in values)
            case ("record", name, payload) if name in _RECORDS:
                cls = _RECORDS[name]
                if cls is t.ObservationProvenance:
                    payload = {"verification_status": None, **payload}
                if set(payload) != {f.name for f in fields(cls)}:
                    raise ValueError(f"Unexpected or missing fields for {name}")
                return cls(**_unpack(payload))
        raise ValueError("Unknown observable record tag")
    if item is None or isinstance(item, (str, date, bool, int, Decimal, Fraction, float,
                                         DateRange, TimeInterval, UTCTimestamp)):
        return item
    raise TypeError("Unsupported decoded value")


@_codec_errors
def to_dict(value) -> dict:
    if _RECORDS.get(type(value).__name__) is not type(value):
        raise TypeError("Expected a registered observable record")
    return {"schema_version": SCHEMA_VERSION, "document": calendar_codec.to_dict(_pack(value))}


def validate_schema_version(version):
    if isinstance(version, Mapping):
        version = version.get("schema_version")
    if version != SCHEMA_VERSION:
        raise ObservableSerialisationError(f"Unsupported observable schema {version!r}")
    return version


@_codec_errors
def migrate_payload(payload, *, target_version=SCHEMA_VERSION):
    """Explicit v0 migration. Unknown versions are never guessed."""
    if not isinstance(payload, Mapping):
        raise TypeError("Expected a mapping")
    validate_schema_version(target_version)
    if payload.get("schema_version") == SCHEMA_VERSION:
        return to_dict(from_dict(payload))
    if payload.get("schema_version") != "0" or set(payload) != {"schema_version", "kind", "data"}:
        raise ValueError("Unsupported legacy observation schema")
    from .adapters.mapping import parse_observation_record
    if payload["kind"] == "observation":
        return to_dict(parse_observation_record(payload["data"]))
    if payload["kind"] == "series":
        rows = tuple(map(parse_observation_record, payload["data"]))
        if not rows:
            raise ValueError("An empty legacy series lacks a reference")
        return to_dict(t.ObservationSeries(observable_reference=rows[0].observable_reference, observations=rows))
    raise ValueError("Unsupported legacy record kind")


@_codec_errors
def from_dict(payload):
    validate_schema_version(payload)
    if set(payload) != {"schema_version", "document"}:
        raise ValueError("Invalid observation document fields")
    item = _unpack(calendar_codec.from_dict(payload["document"]))
    if _RECORDS.get(type(item).__name__) is not type(item):
        raise ValueError("Expected an observable record")
    return item


def to_json(value, *, indent=None):
    return json.dumps(to_dict(value), ensure_ascii=False, sort_keys=True, allow_nan=False,
                      indent=indent, separators=(",", ":") if indent is None else None)


@_codec_errors
def from_json(text):
    from .adapters.json import _unique, _invalid
    return from_dict(json.loads(text, object_pairs_hook=_unique, parse_constant=_invalid))


def to_bytes(value):
    return to_json(value).encode("utf-8")


@_codec_errors
def from_bytes(data):
    if not isinstance(data, bytes):
        raise TypeError("Expected bytes")
    return from_json(data.decode("utf-8"))


def to_json_lines(records):
    return "".join(to_json(item) + "\n" for item in records)


@_codec_errors
def from_json_lines(text):
    if not isinstance(text, str):
        raise TypeError("Expected JSON Lines text")
    return tuple(from_json(line) for line in text.splitlines() if line.strip())


def _rows(records):
    for item in records:
        yield {"kind": type(item).__name__, "payload": to_json(item)}


def _read_rows(rows):
    for row in rows:
        item = from_json(row["payload"])
        if type(item).__name__ != row["kind"]:
            raise ObservableSerialisationError("Tabular record kind mismatch")
        yield item


def to_dataframe(records):
    import pandas as pd
    return pd.DataFrame.from_records(_rows(records), columns=["kind", "payload"])


@_codec_errors
def from_dataframe(frame):
    return tuple(_read_rows(frame.to_dict(orient="records")))


def to_arrow(records):
    import pyarrow as pa
    schema = pa.schema([("kind", pa.string()), ("payload", pa.large_string())])
    return pa.Table.from_pylist(list(_rows(records)), schema=schema)


@_codec_errors
def from_arrow(table):
    return tuple(_read_rows(table.to_pylist()))


def to_parquet(records, path):
    from pyarrow.parquet import write_table
    write_table(to_arrow(records), path)


def from_parquet(path):
    from pyarrow.parquet import read_table
    return from_arrow(read_table(path))


class ObservationCodec:
    encode = staticmethod(to_dict)
    decode = staticmethod(from_dict)


canonicalise = to_json
serialise_observation = to_dict
deserialise_observation = from_dict
serialise_series = to_dict
deserialise_series = from_dict
