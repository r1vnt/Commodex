"""Versioned, offline interchange for instrument definitions.

Built-ins use their existing field codecs. Other Python types require explicit
registration by trusted application code. Payloads never select import paths.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import fields
from functools import wraps
import json
import math
from threading import RLock

from ...core.calendar.lifecycle.types import content_hash
from ...core.calendar.types import DateRange, DeliveryPeriod, TimeInterval
from ...core.conventions.serialisation import SerialisationLimits
from ..specifications.serialisation import MAX_PAYLOAD_BYTES, canonicalise as _canonical_json
from . import quantity
from .base import BaseInstrument, CompositeInstrument, CustomInstrument
from .dependencies import detect_dependency_cycles
from .exceptions import (
    CircularInstrumentCompositionError, InstrumentSerialisationError, InstrumentVersionError,
    _chain_errors,
)
from .metadata import known_from
from .normalisation import _check_fields, _validate_number_tag
from .protocols import InstrumentCodecProtocol, InstrumentProtocol
from .terms import _TERM_CLASSES
from .types import (
    INSTRUMENT_SCHEMA_VERSION, InstrumentCompositionResult, InstrumentFingerprint, InstrumentLeg, InstrumentMetadata,
    InstrumentSnapshot, InstrumentTerms, _coerce_utc, _decode_value, _encode_value,
)

SCHEMA_VERSION = INSTRUMENT_SCHEMA_VERSION
_LIMITS = SerialisationLimits(max_bytes=MAX_PAYLOAD_BYTES)
_BUILTINS = {cls.instrument_class_name: cls for cls in (BaseInstrument, CompositeInstrument, CustomInstrument)}
_RECORDS = {cls.__name__: cls for cls in (
    quantity.FixedQuantity, quantity.RateQuantity, quantity.ProfiledQuantity,
    quantity.QuantityProfileSlice, quantity.VariableQuantity, quantity.NominatedQuantity,
    quantity.MeteredQuantity, quantity.IndexMultiplierQuantity, quantity.EntitlementQuantity,
    quantity.CompositeQuantity, quantity.FormulaQuantity, quantity.ContingentQuantity,
    quantity.ScheduledQuantity, quantity.QuantityScheduleEntry, quantity.UnlimitedQuantity,
    DateRange, TimeInterval, DeliveryPeriod,
)}
_TAGS = {"decimal", "fraction", "date", "datetime", "utc_timestamp"}
_TERM_TAGS = {name: cls().to_dict()["__term_type__"] for name, cls in _TERM_CLASSES.items()}
_CODECS: dict[str, tuple[type, InstrumentCodecProtocol]] = {}
_TAG_BY_TYPE: dict[type, str] = {}
_MIGRATIONS: dict[tuple[str, str], Callable[[dict], Mapping]] = {}
_LOCK = RLock()


def register_instrument_codec(instrument_type: type, codec: InstrumentCodecProtocol) -> None:
    """Allow one exact Python type and one unique wire tag. Registration is process-local."""
    if not isinstance(instrument_type, type) or not isinstance(codec, InstrumentCodecProtocol):
        raise TypeError("Expected an instrument class and an InstrumentCodecProtocol")
    tag = codec.type_tag
    if not isinstance(tag, str) or not tag.strip() or tag != tag.strip():
        raise InstrumentSerialisationError("A non-blank codec type_tag is required")
    if not callable(codec.encode) or not callable(codec.decode):
        raise TypeError("Codec encode and decode must be callable")
    with _LOCK:
        if tag in _BUILTINS or tag in _CODECS or instrument_type in _BUILTINS.values() or instrument_type in _TAG_BY_TYPE:
            raise InstrumentSerialisationError("Instrument class or codec tag already registered")
        _CODECS[tag] = (instrument_type, codec)
        _TAG_BY_TYPE[instrument_type] = tag


def validate_schema_version(version: str | Mapping) -> str:
    if isinstance(version, Mapping):
        version = version.get("schema_version")
    if version != SCHEMA_VERSION:
        raise InstrumentVersionError(
            f"Unsupported instrument schema version {version!r}", field_path="schema_version",
            expected=SCHEMA_VERSION, actual=version,
        )
    return version


def register_migration(from_version: str, to_version: str, migrator: Callable[[dict], Mapping]) -> None:
    """Register an explicit, direct transition. Reads never run migrations implicitly."""
    if not all(isinstance(s, str) and s.strip() for s in (from_version, to_version)) or from_version == to_version:
        raise InstrumentVersionError("Expected distinct source and target versions")
    if not callable(migrator):
        raise TypeError("Expected a callable migration")
    with _LOCK:
        key = (from_version, to_version)
        if key in _MIGRATIONS:
            raise InstrumentVersionError("Migration already registered")
        _MIGRATIONS[key] = migrator


def _boundary(fn):
    @wraps(fn)
    @_chain_errors(InstrumentSerialisationError)
    def call(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (InstrumentSerialisationError, InstrumentVersionError, CircularInstrumentCompositionError):
            raise
        except RecursionError as exc:
            raise CircularInstrumentCompositionError("Circular or excessively deep instrument") from exc
        except (ValueError, TypeError, LookupError, AttributeError, ArithmeticError) as exc:
            raise InstrumentSerialisationError(f"{fn.__name__}: {exc}") from exc
    return call


def _wire_copy(data, *, check_tags=True):
    """Copy plain wire data, bounding recursion and tracking ancestors, not shared siblings."""
    active = set()
    nodes = 0

    def visit(value, depth):
        nonlocal nodes
        nodes += 1
        if depth > _LIMITS.max_depth or nodes > _LIMITS.max_nodes:
            raise InstrumentSerialisationError("Instrument payload exceeds structural limits")
        if value is None or isinstance(value, (str, int, bool)):
            return value
        if isinstance(value, float) and math.isfinite(value):
            return value
        if id(value) in active:
            raise CircularInstrumentCompositionError("Circular instrument payload")
        active.add(id(value))
        try:
            if isinstance(value, (tuple, list)):
                return [visit(v, depth + 1) for v in value]
            if not isinstance(value, Mapping) or not all(isinstance(k, str) for k in value):
                raise InstrumentSerialisationError("Expected finite JSON values and string keys")
            if check_tags:
                if "__type__" in value:
                    tag = value["__type__"]
                    keys = {"numerator", "denominator"} if tag == "fraction" else {"value"}
                    if tag not in _TAGS or set(value) != keys | {"__type__"}:
                        raise InstrumentSerialisationError(f"Unsupported or malformed value tag {tag!r}")
                    _validate_number_tag(value)
                if "__dataclass__" in value and value["__dataclass__"] not in _RECORDS:
                    raise InstrumentSerialisationError("Unrecognised record tag")
            return {k: visit(v, depth + 1) for k, v in value.items()}
        finally:
            active.remove(id(value))

    return visit(data, 0)


@_boundary
def migrate_payload(payload: Mapping, *, target_version: str = SCHEMA_VERSION) -> dict:
    data = _wire_copy(payload, check_tags=False)
    source = data.get("schema_version")
    if source == target_version:
        return data
    migrate = _MIGRATIONS.get((source, target_version))
    if migrate is None:
        raise InstrumentVersionError(f"No registered migration from {source!r} to {target_version!r}")
    result = _wire_copy(migrate(data))
    if result.get("schema_version") != target_version:
        raise InstrumentVersionError("Migration returned the wrong schema version")
    return result


def _quantity_record(value):
    if isinstance(value, list):
        return tuple(_quantity_record(v) for v in value)
    if isinstance(value, dict) and "__dataclass__" in value:
        cls = _RECORDS[value["__dataclass__"]]
        return cls(**{k: _quantity_record(v) for k, v in value.items() if k != "__dataclass__"})
    return _decode_value(value)


def _check_leg(data):
    _check_fields(data, InstrumentLeg)
    for child in data.get("child_legs", ()):
        _check_leg(child)


def _terms_data(data):
    _check_fields(data, InstrumentTerms)
    for leg in data.get("legs", ()):
        _check_leg(leg)
    for name, cls in _TERM_CLASSES.items():
        section = data.get(name)
        if section is None:
            continue
        if not isinstance(section, dict):
            raise InstrumentSerialisationError(f"Expected a mapping for {name}")
        if name == "quantity" and "__dataclass__" in section:
            continue
        _check_fields(section, cls)
        if section.get("__term_type__", _TERM_TAGS[name]) != _TERM_TAGS[name]:
            raise InstrumentSerialisationError(f"Incorrect term type for {name}")
    raw = data.get("quantity")
    if isinstance(raw, dict) and "__dataclass__" in raw:
        model = _quantity_record(raw)
        if not isinstance(model, quantity.BaseQuantityModel):
            raise InstrumentSerialisationError("Expected a quantity model")
        return {**data, "quantity": model}
    return data


def _check_cycles(instrument):
    if isinstance(instrument, BaseInstrument) and detect_dependency_cycles(instrument):
        raise CircularInstrumentCompositionError("Circular instrument dependency", instrument_id=instrument.instrument_id)


def _identity(item):
    return {"instrument_id": str(item.instrument_id), "version": str(item.version),
            "instrument_type": str(item.instrument_type)}


def _encode_instrument(item):
    if type(item) in _BUILTINS.values():
        data = item.to_dict(include_fingerprint=False)
        if isinstance(item, CompositeInstrument):
            data["components"] = [_encode_instrument(child) for child in item.components]
        return data
    tag = _TAG_BY_TYPE.get(type(item))
    if tag is None or not isinstance(item, InstrumentProtocol):
        raise InstrumentSerialisationError(f"No registered instrument codec for {type(item).__name__}")
    body = _CODECS[tag][1].encode(item)
    if not isinstance(body, Mapping):
        raise InstrumentSerialisationError("Codec must encode a mapping")
    return {"schema_version": SCHEMA_VERSION, "instrument_class": tag, **_identity(item),
            "payload": _encode_value(body)}


def _decode_instrument(data):
    validate_schema_version(data)
    if "fingerprint" in data:
        data = dict(data)
        if data.pop("fingerprint") != content_hash(data):
            raise InstrumentSerialisationError("Instrument fingerprint mismatch")
    tag = data["instrument_class"]
    for key in ("instrument_id", "instrument_type", "version"):
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise InstrumentSerialisationError(f"Invalid {key}")
    if tag in _CODECS:
        cls, codec = _CODECS[tag]
        if (set(data) != {"schema_version", "instrument_class", "instrument_id", "instrument_type", "version", "payload"}
                or not isinstance(data.get("payload"), dict)):
            raise InstrumentSerialisationError("Malformed codec envelope")
        item = codec.decode(_decode_value(data["payload"]))
        if type(item) is not cls or not isinstance(item, InstrumentProtocol):
            raise InstrumentSerialisationError("Codec returned the wrong instrument type")
    elif tag in _BUILTINS:
        cls = _BUILTINS[tag]
        unknown = set(data) - {f.name for f in fields(cls)} - {"schema_version", "instrument_class"}
        if unknown:
            raise InstrumentSerialisationError(f"Unknown instrument fields {sorted(unknown)}")
        body = {**data, "terms": _terms_data(data["terms"])}
        if cls is CustomInstrument:
            item = cls.from_dict(body)
        else:
            kwargs = cls._common_kwargs_from_dict(body)
            if cls is CompositeInstrument:
                kwargs.update(
                    components=tuple(_decode_instrument(c) for c in data["components"]),
                    component_weights=_decode_value(data.get("component_weights", [])),
                    composition_rule=data.get("composition_rule", "bundle"),
                )
            item = cls(**kwargs)
    else:
        raise InstrumentSerialisationError(f"Unregistered instrument class {tag!r}")
    if any(data[k] != v for k, v in _identity(item).items()):
        raise InstrumentSerialisationError("Reconstructed instrument identity mismatch")
    return item


def _envelope(kind, body):
    return {"schema_version": SCHEMA_VERSION, "kind": kind, "payload": body}


@_boundary
def to_dict(value) -> dict:
    """Return a detached, versioned dictionary with ordered legs and components."""
    if isinstance(value, InstrumentTerms):
        data = _envelope("terms", value.to_dict())
    elif isinstance(value, InstrumentLeg):
        data = _envelope("leg", value.to_dict())
    elif isinstance(value, InstrumentSnapshot):
        _verify_snapshot(value)
        data = _envelope("snapshot", value.to_dict())
    elif isinstance(value, InstrumentCompositionResult):
        data = _envelope("composition", {
            "instrument": serialise_instrument(value.instrument),
            "component_ids": list(value.component_ids),
            "weights": _encode_value(value.weights),
            "composition_rule": value.composition_rule,
            "warnings": list(value.warnings),
            "fingerprint": value.fingerprint.to_dict() if value.fingerprint else None,
        })
    else:
        data = _encode_instrument(value)
        _check_cycles(value)
    return _wire_copy(data)


@_boundary
def from_dict(payload: Mapping):
    data = _wire_copy(payload)
    validate_schema_version(data)
    if "kind" not in data:
        item = _decode_instrument(data)
        _check_cycles(item)
        return item
    if set(data) != {"schema_version", "kind", "payload"} or not isinstance(data["payload"], dict):
        raise InstrumentSerialisationError("Malformed instrument record envelope")
    kind, body = data["kind"], data["payload"]
    if kind == "terms":
        return InstrumentTerms.from_dict(_terms_data(body))
    if kind == "leg":
        _check_leg(body)
        return InstrumentLeg.from_dict(body)
    if kind == "composition":
        return InstrumentCompositionResult(
            **{**body, "instrument": deserialise_instrument(body["instrument"]),
               "weights": _decode_value(body["weights"]),
               "fingerprint": InstrumentFingerprint.from_dict(body["fingerprint"]) if body["fingerprint"] else None}
        )
    if kind == "snapshot":
        snapshot = InstrumentSnapshot(
            **{**body, "fingerprint": InstrumentFingerprint.from_dict(body["fingerprint"]),
               "metadata": InstrumentMetadata.from_dict(body["metadata"]) if body.get("metadata") else None}
        )
        _verify_snapshot(snapshot)
        return snapshot
    raise InstrumentSerialisationError(f"Unknown instrument record kind {kind!r}")


def _bounded(text):
    if len(text.encode("utf-8")) > MAX_PAYLOAD_BYTES:
        raise InstrumentSerialisationError("Instrument payload exceeds byte limit")
    return text


@_boundary
def canonicalise(value) -> str:
    """Canonical JSON of the wire data. Array order carries contractual meaning."""
    data = _wire_copy(value) if isinstance(value, Mapping) else to_dict(value)
    text = _canonical_json(data)
    # Match Calendar content_hash for non-ASCII identifiers and metadata.
    if not text.isascii():
        text = json.dumps(data, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return _bounded(text)


def fingerprint(value) -> str:
    return content_hash(_wire_copy(value) if isinstance(value, Mapping) else to_dict(value))


@_boundary
def to_json(value, *, canonical=False, indent=None) -> str:
    if canonical:
        return canonicalise(value)
    return _bounded(json.dumps(to_dict(value), ensure_ascii=False, allow_nan=False, indent=indent))


def _unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise InstrumentSerialisationError(f"Duplicate JSON field {key!r}")
        obj[key] = value
    return obj


@_boundary
def from_json(text: str):
    return from_dict(json.loads(_bounded(text), object_pairs_hook=_unique_object))


def to_bytes(value) -> bytes:
    return canonicalise(value).encode("utf-8")


@_boundary
def from_bytes(raw: bytes):
    if len(raw) > MAX_PAYLOAD_BYTES:
        raise InstrumentSerialisationError("Instrument payload exceeds byte limit")
    return from_json(raw.decode("utf-8"))


def to_json_lines(items: Iterable) -> str:
    return _bounded("".join(canonicalise(item) + "\n" for item in items))


def from_json_lines(text: str) -> tuple:
    items = []
    for number, line in enumerate(_bounded(text).split("\n"), 1):
        if line.strip():
            try:
                items.append(from_json(line))
            except (InstrumentSerialisationError, InstrumentVersionError, CircularInstrumentCompositionError) as exc:
                raise InstrumentSerialisationError(
                    f"Invalid JSON Lines record on line {number}: {exc}", context={"line": number},
                ) from exc
    instruments = [item for item in items if isinstance(item, BaseInstrument)]
    if len(instruments) > 1 and detect_dependency_cycles(instruments):
        raise CircularInstrumentCompositionError("Circular instrument references across JSON Lines records")
    return tuple(items)


to_jsonl = to_json_lines
from_jsonl = from_json_lines


def _verify_snapshot(snapshot):
    payload = snapshot.payload
    fp = snapshot.fingerprint
    if not fp or fp.algorithm != "sha256" or fp.digest != content_hash(payload):
        raise InstrumentSerialisationError("Snapshot fingerprint mismatch")
    validate_schema_version(fp.schema_version)
    validate_schema_version(payload)
    if (payload.get("instrument_id") != snapshot.instrument_id or payload.get("version") != snapshot.version
            or fp.instrument_id not in (None, snapshot.instrument_id) or fp.version not in (None, snapshot.version)):
        raise InstrumentSerialisationError("Snapshot identity or version mismatch")


def to_snapshot(instrument, *, as_of, effective_date=None, snapshot_id=None, captured_at=None, metadata=None):
    """Capture a definition at an explicit knowledge time, without reading the clock."""
    as_of = _coerce_utc(as_of, "as_of")
    if as_of is None:
        raise InstrumentVersionError("Snapshot requires an explicit knowledge timestamp")
    provenance = getattr(instrument, "metadata", None)
    if isinstance(provenance, InstrumentMetadata):
        available = known_from(provenance)
        if available and available.value > as_of.value:
            raise InstrumentVersionError("Instrument metadata was not known at the snapshot cutoff")
    data = serialise_instrument(instrument)
    return InstrumentSnapshot(
        snapshot_id=snapshot_id or content_hash({"payload": data, "as_of": as_of, "effective_date": effective_date}),
        instrument_id=data["instrument_id"], version=data["version"], payload=data,
        as_of=as_of, effective_date=effective_date, captured_at=captured_at, metadata=metadata,
    )


def from_snapshot(snapshot: InstrumentSnapshot):
    _verify_snapshot(snapshot)
    return deserialise_instrument(snapshot.payload)


def _require(value, expected):
    if not isinstance(value, expected):
        raise InstrumentSerialisationError(f"Unexpected record type {type(value).__name__}")
    return value


def serialise_instrument(instrument, *, schema_version=SCHEMA_VERSION) -> dict:
    validate_schema_version(schema_version)
    return to_dict(_require(instrument, InstrumentProtocol))


def deserialise_instrument(payload):
    if isinstance(payload, InstrumentSnapshot):
        return from_snapshot(payload)
    if isinstance(payload, str):
        item = from_json(payload)
    elif isinstance(payload, bytes):
        item = from_bytes(payload)
    else:
        item = from_dict(payload)
    return _require(item, InstrumentProtocol)


def serialise_terms(terms: InstrumentTerms) -> dict:
    return to_dict(_require(terms, InstrumentTerms))


def deserialise_terms(payload: Mapping) -> InstrumentTerms:
    return _require(from_dict(payload), InstrumentTerms)


def serialise_leg(leg: InstrumentLeg) -> dict:
    return to_dict(_require(leg, InstrumentLeg))


def deserialise_leg(payload: Mapping) -> InstrumentLeg:
    return _require(from_dict(payload), InstrumentLeg)


def serialise_composition(value: CompositeInstrument | InstrumentCompositionResult) -> dict:
    return to_dict(_require(value, (CompositeInstrument, InstrumentCompositionResult)))


def deserialise_composition(payload: Mapping) -> CompositeInstrument | InstrumentCompositionResult:
    return _require(from_dict(payload), (CompositeInstrument, InstrumentCompositionResult))


__all__ = (
    "SCHEMA_VERSION", "MAX_PAYLOAD_BYTES", "serialise_instrument", "deserialise_instrument",
    "serialise_terms", "deserialise_terms", "serialise_leg", "deserialise_leg",
    "serialise_composition", "deserialise_composition", "to_dict", "from_dict",
    "to_json", "from_json", "to_json_lines", "from_json_lines", "to_jsonl", "from_jsonl",
    "to_bytes", "from_bytes", "to_snapshot", "from_snapshot", "canonicalise", "fingerprint",
    "validate_schema_version", "migrate_payload", "register_migration", "register_instrument_codec",
)
