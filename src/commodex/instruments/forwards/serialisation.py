"""Lossless forward serialisation (section 28).

Contracts, legs, structures, quantity and delivery profiles, sector forwards,
term records and resolution results are written in Core's bounded document
format inside a versioned envelope ``(schema, data, fingerprint)``.

* **Lossless.** Decimals stay decimals, dates stay dates, enums keep their
  class, and ``from_json(to_json(x)) == x``. Mappings with non-text keys
  (for example date-weighted averages) are kept as ordered pairs.
* **Safe.** Only frozen records and enums defined in Commodex instrument and
  convention packages can be rebuilt; a payload cannot name a module to import
  or a function to call. Derived fields (``init=False``) are rebuilt by the
  records themselves.
* **Checked.** The envelope carries a SHA-256 digest of the data, so a
  tampered or truncated document is rejected rather than half-loaded.
* **Deterministic.** The same value always serialises to the same text.

The machinery is the shared
:class:`~commodex.instruments.base.support.serialisation.RecordSerialiser`;
Forwards supplies its packages, schema and error class.
"""

from __future__ import annotations

from collections.abc import Mapping

from ..base.support.serialisation import RecordSerialiser
from .exceptions import ForwardSerialisationError
from .versioning import SCHEMA, SCHEMA_VERSION

__all__ = ["SCHEMA_VERSION", "SERIALISER", "dumps_value", "from_dict", "from_json", "migrate_payload", "registered_records", "to_dict",
           "to_json"]

SERIALISER = RecordSerialiser(family="forward", packages=("commodex.instruments.forwards",
                                                          "commodex.instruments.spot"),
                              schema=SCHEMA, error=ForwardSerialisationError)


def registered_records() -> Mapping[str, type]:
    """The record classes resolved so far; any allowed record resolves on first use."""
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
    """Read a payload of any supported schema and write it at the current schema."""
    return SERIALISER.migrate_payload(payload)


def dumps_value(value) -> str:
    """Canonical text of a value without the envelope (used for fingerprints)."""
    return SERIALISER.dumps_value(value)
