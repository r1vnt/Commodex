"""Lossless futures serialisation.

The machinery is the shared
:class:`~commodex.instruments.base.support.serialisation.RecordSerialiser`
(lossless, allow-listed, digest-checked, deterministic); Futures supplies
only its package, schema and error class.
"""

from __future__ import annotations

from collections.abc import Mapping

from ..base.support.serialisation import RecordSerialiser
from .exceptions import FuturesSerialisationError
from .versioning import SCHEMA, SCHEMA_VERSION

__all__ = ["SCHEMA_VERSION", "SERIALISER", "dumps_value", "from_dict", "from_json", "migrate_payload",
           "registered_records", "to_dict", "to_json"]

SERIALISER = RecordSerialiser(family="futures", packages=("commodex.instruments.futures",), schema=SCHEMA,
                              error=FuturesSerialisationError)


def registered_records() -> Mapping[str, type]:
    return SERIALISER.records()


def to_dict(value):
    return SERIALISER.to_dict(value)


def from_dict(payload):
    return SERIALISER.from_dict(payload)


def to_json(value) -> str:
    return SERIALISER.to_json(value)


def from_json(text: str):
    return SERIALISER.from_json(text)


def migrate_payload(payload):
    return SERIALISER.migrate_payload(payload)


def dumps_value(value) -> str:
    return SERIALISER.dumps_value(value)
