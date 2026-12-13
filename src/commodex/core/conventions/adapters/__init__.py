"""Convention provider adapter interfaces for external and programmatic convention sources."""

from __future__ import annotations

from ..protocols import ConventionProvider
from .base import (
    AdapterError,
    BaseConventionProvider,
    ConventionNotFoundError,
    parse_convention_spec,
    serialize_convention_spec,
)
from .composite import CompositeConflictPolicy, CompositeConventionProvider
from .csv import CsvConventionProvider
from .custom import CustomConventionProvider
from .json import JsonConventionProvider, export_conventions_json
from .mapping import MappingConventionProvider
from .memory import MemoryConventionProvider
from .snapshot import ConventionSnapshotManifest, SnapshotConventionProvider

__all__ = [
    "AdapterError",
    "BaseConventionProvider",
    "CompositeConflictPolicy",
    "CompositeConventionProvider",
    "ConventionNotFoundError",
    "ConventionProvider",
    "ConventionSnapshotManifest",
    "CsvConventionProvider",
    "CustomConventionProvider",
    "JsonConventionProvider",
    "MappingConventionProvider",
    "MemoryConventionProvider",
    "SnapshotConventionProvider",
    "export_conventions_json",
    "parse_convention_spec",
    "serialize_convention_spec",
]
