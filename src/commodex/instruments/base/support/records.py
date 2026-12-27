"""Versioned external records shared by every family's adapters.

Every record is a JSON envelope::

    {"schema_version": "1.0.0", "record_type": "...",
     "source_type": "synthetic" | "user_defined" | "external_provider",
     "source_id": "...", "recorded_at": "2027-02-10T15:00:00Z", "data": {...}}

This module holds what does not depend on the family: the packaged Draft
2020-12 schema validator with strict date and timestamp formats, the
provenance stamped onto metadata (a synthetic record is tagged
``synthetic`` and must have a ``SYNTHETIC.`` source id), the latest
timestamp a record carries, and a JSON reader that refuses duplicate keys.
Nothing here opens paths or URLs.
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from datetime import datetime
from functools import cache
from importlib.resources import files

from ..enums import VerificationStatus
from ..types import InstrumentMetadata

__all__ = ["SCHEMA_VERSION", "SOURCE_STATUS", "SYNTHETIC_PREFIX", "available_at", "load_json", "packaged_schema", "record_schema",
           "schema_validator", "stamped_metadata"]

SCHEMA_VERSION = "1.0.0"
SYNTHETIC_PREFIX = "SYNTHETIC."
SOURCE_STATUS = {"synthetic": VerificationStatus.SYNTHETIC, "user_defined": VerificationStatus.USER_DEFINED,
                 "external_provider": VerificationStatus.EXTERNALLY_SUPPLIED}


def packaged_schema(package: str, record_type: str) -> dict:
    """An independent copy of ``package``'s ``reference_data/schemas/<record_type>.schema.json``."""
    root = files(package).joinpath("reference_data", "schemas")
    return json.loads(root.joinpath(f"{record_type}.schema.json").read_text(encoding="utf-8"))


@cache
def schema_validator(package: str, record_type: str):
    """A Draft 2020-12 validator for one packaged schema, with strict ``date`` and ``date-time`` formats."""
    from jsonschema import Draft202012Validator, FormatChecker

    checker = FormatChecker()

    @checker.checks("date-time", raises=ValueError)
    def timestamp(value):
        if not isinstance(value, str):
            return True
        if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:[0-5]\d)", value):
            return False
        return datetime.fromisoformat(value).utcoffset() is not None

    @checker.checks("date", raises=ValueError)
    def day(value):
        if not isinstance(value, str):
            return True
        datetime.strptime(value, "%Y-%m-%d")
        return True

    return Draft202012Validator(packaged_schema(package, record_type), format_checker=checker)


def stamped_metadata(base: InstrumentMetadata | None, source_type: str, source_id: str,
                     recorded_at: datetime) -> InstrumentMetadata:
    """``base`` with the record's provenance; a synthetic record is tagged ``synthetic``."""
    base = base or InstrumentMetadata()
    tags = base.tags if "synthetic" in base.tags or source_type != "synthetic" else (*base.tags, "synthetic")
    return replace(base, source_type=source_type, source_id=base.source_id or source_id,
                   verification_status=SOURCE_STATUS[source_type], recorded_at=recorded_at, tags=tags,
                   verified_by=None, verification_reference=None)


def _stamps(data):
    if isinstance(data, dict):
        for key, item in data.items():
            if isinstance(item, (dict, list)):
                yield from _stamps(item)
            elif key.endswith("_at") and isinstance(item, str):
                yield datetime.fromisoformat(item)
    elif isinstance(data, list):
        for item in data:
            yield from _stamps(item)


def available_at(recorded_at: datetime, data) -> datetime:
    """The latest of ``recorded_at`` and every ``*_at`` timestamp in ``data``."""
    return max([recorded_at, *_stamps(data)])


def load_json(text: str | bytes, *, error: type[Exception] = ValueError):
    """Decode caller-supplied JSON text, refusing duplicate keys. Never opens paths or URLs."""
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise error("Duplicate JSON property")
        return result

    try:
        return json.loads(text, object_pairs_hook=unique)
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise error("Malformed record JSON") from exc


# --- Schemas derived from record classes -------------------------------------------------------------------------------

_TEXT = {"type": "string", "pattern": "\\S"}
_SCALARS = {
    "Decimal": {"type": "string", "pattern": "^-?[0-9]+(\\.[0-9]+)?$"},
    "date": {"type": "string", "format": "date"},
    "datetime": {"type": "string", "format": "date-time"},
    "time": {"type": "string", "pattern": "^\\d\\d:\\d\\d(:\\d\\d)?$"},
    "str": _TEXT,
    "int": {"type": "integer"},
    "bool": {"type": "boolean"},
}


def record_schema(cls, defs: dict, *, special=None) -> dict:
    """A JSON schema reference for dataclass ``cls``, adding it (and every record it holds) to ``defs``.

    The schema follows the class's own annotations, so it cannot drift from
    the code: exact values are strings, dates and timestamps carry formats,
    enums list their values, a field without a default is required and no
    undeclared property is allowed. ``special`` maps a type to its own schema
    (for example a party given either as an id or as an object).
    """
    import dataclasses
    import typing

    special = dict(special or {})

    def of(hint):
        origin, args = typing.get_origin(hint), typing.get_args(hint)
        if hint in special:
            return special[hint]
        if origin in (typing.Union, __import__("types").UnionType):
            members = [of(a) for a in args if a is not type(None)]
            if type(None) in args:
                members.append({"type": "null"})
            unique = []
            for member in members:
                if member not in unique:
                    unique.append(member)
            return unique[0] if len(unique) == 1 else {"anyOf": unique}
        if origin in (tuple, list, set, frozenset):
            item = args[0] if args else typing.Any
            return {"type": "array", "items": {} if item is Ellipsis else of(item)}
        if origin is not None and getattr(origin, "__name__", "") in ("Mapping", "dict", "MappingProxyType"):
            value = args[1] if len(args) == 2 else typing.Any
            return {"type": "object", "additionalProperties": of(value)}
        if hint is typing.Any or hint is object:
            return {}
        supertype = getattr(hint, "__supertype__", None)
        if supertype is not None:
            return of(supertype)
        if isinstance(hint, type):
            from enum import Enum

            if issubclass(hint, Enum):
                return {"enum": [m.value for m in hint]}
            if dataclasses.is_dataclass(hint):
                return record_schema(hint, defs, special=special)
            for base in hint.__mro__:
                if base.__name__ in _SCALARS and base.__module__ in ("builtins", "decimal", "datetime"):
                    return _SCALARS[base.__name__]
        return {}

    name = cls.__qualname__.replace(".", "_")
    ref = {"$ref": f"#/$defs/{name}"}
    if name in defs:
        return ref
    defs[name] = {}  # placeholder: a record may hold itself
    hints = typing.get_type_hints(cls)
    properties, required = {}, []
    for f in dataclasses.fields(cls):
        if not f.init or f.name.startswith("_"):
            continue
        properties[f.name] = of(hints[f.name])
        if f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING:
            required.append(f.name)
    defs[name] = {"type": "object", "additionalProperties": False, "required": required, "properties": properties}
    return ref
