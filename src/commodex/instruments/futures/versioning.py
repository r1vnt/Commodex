"""Futures document schema and its migrations.

The step machinery is the shared
:class:`~commodex.instruments.base.support.SchemaMigrations`; Futures
supplies only its schema version. Contract revisions themselves are kept by
listing (specification versions) and lifecycle records, not here.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from ..base.support.migrations import SchemaMigrations, rename_record_fields
from .exceptions import FuturesSerialisationError

__all__ = ["SCHEMA", "SCHEMA_VERSION", "migrate_document", "migrations", "register_migration",
           "rename_record_fields"]

SCHEMA_VERSION = "futures/1"

SCHEMA = SchemaMigrations(SCHEMA_VERSION, family="futures", error=FuturesSerialisationError)


def register_migration(from_version: str, to_version: str, upgrade: Callable[[object], object]) -> None:
    SCHEMA.register(from_version, to_version, upgrade)


def migrations() -> Mapping[str, str]:
    return SCHEMA.steps()


def migrate_document(document):
    return SCHEMA.migrate(document)
