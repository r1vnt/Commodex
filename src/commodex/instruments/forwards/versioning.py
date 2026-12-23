"""Historical revisions and schema migrations (section 28).

*Revisions* of a forward's terms are kept by the section 12 lifecycle record,
``ContractTermsRecord``, which this module re-exports together with
:func:`terms_as_of`, a convenience for reading the terms in force on a date
as known at a time.

*Schemas* describe the serialised document envelope ``(schema, data,
fingerprint)``. :data:`SCHEMA_VERSION` is the version written today. Older
documents are upgraded step by step through registered migrations; each step
names the version it reads and the version it writes, and the chain must end
at the current version. Migrations rewrite the document only: they never
re-evaluate contractual terms.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import date, datetime
from threading import RLock

from .exceptions import ForwardSerialisationError
from .lifecycle.amendments import ContractTermsRecord, TermsVersion

SCHEMA_VERSION = "forwards/1"

_lock = RLock()
_MIGRATIONS: dict[str, tuple[str, Callable]] = {}


def register_migration(from_version: str, to_version: str, upgrade: Callable[[object], object]) -> None:
    """Register one upgrade step. Each source version may have one step, and no loop may form."""
    if not callable(upgrade):
        raise ForwardSerialisationError("A migration must be callable")
    with _lock:
        if from_version in _MIGRATIONS:
            raise ForwardSerialisationError(f"A migration from {from_version} is already registered")
        seen, step = {from_version}, to_version
        while step in _MIGRATIONS:
            step = _MIGRATIONS[step][0]
            if step in seen:
                raise ForwardSerialisationError("Migrations would form a loop")
            seen.add(step)
        _MIGRATIONS[from_version] = (to_version, upgrade)


def migrations() -> Mapping[str, str]:
    with _lock:
        return {source: target for source, (target, _) in sorted(_MIGRATIONS.items())}


def migrate_document(document):
    """Upgrade an envelope to :data:`SCHEMA_VERSION`, one registered step at a time."""
    if not isinstance(document, tuple) or len(document) != 3:
        raise ForwardSerialisationError("Invalid forward document envelope")
    version, steps = document[0], 0
    while version != SCHEMA_VERSION:
        with _lock:
            step = _MIGRATIONS.get(version)
        if step is None:
            raise ForwardSerialisationError(f"Unsupported forward schema {version!r}")
        target, upgrade = step
        document = upgrade(document)
        if not isinstance(document, tuple) or len(document) != 3 or document[0] != target:
            raise ForwardSerialisationError(f"Migration from {version} did not produce a {target} document")
        version, steps = target, steps + 1
        if steps > 64:
            raise ForwardSerialisationError("Migration chain too long")
    return document


def rename_record_fields(tag: str, renames: Mapping[str, str]) -> Callable[[object], object]:
    """A helper for writing migrations: rename fields of every packed record with ``tag``."""
    def walk(value):
        if isinstance(value, tuple):
            if len(value) == 3 and value[0] == "record" and value[1] == tag and isinstance(value[2], Mapping):
                return ("record", tag, {renames.get(k, k): walk(v) for k, v in value[2].items()})
            return tuple(walk(v) for v in value)
        if isinstance(value, Mapping):
            return {k: walk(v) for k, v in value.items()}
        return value
    return walk


def terms_as_of(record: ContractTermsRecord, on: date, *, known_at: datetime | None = None):
    """The terms in force on ``on`` as they were known at ``known_at`` (all recorded revisions if omitted)."""
    return record.terms_as_of(on, known_at=known_at)


__all__ = [
    "SCHEMA_VERSION",
    "ContractTermsRecord",
    "TermsVersion",
    "migrate_document",
    "migrations",
    "register_migration",
    "rename_record_fields",
    "terms_as_of",
]
