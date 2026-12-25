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
re-evaluate contractual terms. The step machinery is the shared
:class:`~commodex.instruments.base.support.SchemaMigrations`.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import date, datetime

from ..base.support.migrations import SchemaMigrations, rename_record_fields
from .exceptions import ForwardSerialisationError
from .lifecycle.amendments import ContractTermsRecord, TermsVersion

SCHEMA_VERSION = "forwards/1"

SCHEMA = SchemaMigrations(SCHEMA_VERSION, family="forward", error=ForwardSerialisationError)


def register_migration(from_version: str, to_version: str, upgrade: Callable[[object], object]) -> None:
    """Register one upgrade step. Each source version may have one step, and no loop may form."""
    SCHEMA.register(from_version, to_version, upgrade)


def migrations() -> Mapping[str, str]:
    return SCHEMA.steps()


def migrate_document(document):
    """Upgrade an envelope to :data:`SCHEMA_VERSION`, one registered step at a time."""
    return SCHEMA.migrate(document)


def terms_as_of(record: ContractTermsRecord, on: date, *, known_at: datetime | None = None):
    """The terms in force on ``on`` as they were known at ``known_at`` (all recorded revisions if omitted)."""
    return record.terms_as_of(on, known_at=known_at)


__all__ = [
    "SCHEMA",
    "SCHEMA_VERSION",
    "ContractTermsRecord",
    "TermsVersion",
    "migrate_document",
    "migrations",
    "register_migration",
    "rename_record_fields",
    "terms_as_of",
]
