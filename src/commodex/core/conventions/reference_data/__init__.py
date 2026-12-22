"""Bundled convention reference data: JSON schemas, synthetic examples, templates and a snapshot manifest.

Everything here is synthetic and only shows the document formats; real
convention data comes from your own providers. Typical use::

    from commodex.core.conventions import reference_data as rd

    rd.schema_names()                       # ('convention', 'day_count', ...)
    rd.validate_convention_records(doc)     # each record against its family schema
    provider = rd.example_provider("examples/synthetic_conventions.json")

Validation needs ``jsonschema`` (``pip install commodex[schemas]``).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ...packaged_reference import PackagedReferenceData, ReferenceDataValidationError, SchemaViolation

__all__ = (
    "DEFAULT_MANIFEST",
    "ManifestEntry",
    "ReferenceDataValidationError",
    "SchemaViolation",
    "document_names",
    "example_provider",
    "get_schema",
    "load",
    "manifest_entries",
    "missing_files",
    "schema_names",
    "unlisted_files",
    "validate",
    "validate_convention_records",
    "violations",
)

DEFAULT_MANIFEST = "manifests/synthetic_snapshot.manifest.json"

_DATA = PackagedReferenceData(__name__)

schema_names = _DATA.schema_names
get_schema = _DATA.get_schema
document_names = _DATA.document_names
load = _DATA.load
validate = _DATA.validate
violations = _DATA.violations
missing_files = _DATA.missing_files
unlisted_files = _DATA.unlisted_files


@dataclass(frozen=True, slots=True)
class ManifestEntry:
    """One file of a snapshot manifest: where it is, which adapter reads it and which schema it follows."""

    path: str
    adapter: str
    schema: str | None


def manifest_entries(manifest: str = DEFAULT_MANIFEST) -> tuple[ManifestEntry, ...]:
    """The entries of a snapshot manifest, with paths relative to this folder and schemas by name."""
    from ...packaged_reference import _normalise

    base = manifest.rsplit("/", 1)[0]
    out = []
    for entry in load(manifest).get("entries", ()):
        schema = entry.get("schema")
        out.append(ManifestEntry(
            path=_normalise(entry["path"], base),
            adapter=str(entry.get("adapter", "json")),
            schema=_normalise(schema, base).rsplit("/", 1)[-1].removesuffix(".schema.json") if schema else None,
        ))
    return tuple(out)


def validate_convention_records(document: Mapping[str, Any] | str) -> tuple[Mapping[str, Any], ...]:
    """Validate every record of a ``{"conventions": [...]}`` document and return the records.

    Each record is checked against the schema of its ``family`` (for example
    ``settlement``), or the generic ``convention`` schema when there is no
    family schema. The first failing record raises, naming its id.
    """
    data = _parse_text(document) if isinstance(document, str) else document
    records = data.get("conventions") if isinstance(data, Mapping) else None
    if not isinstance(records, (list, tuple)):
        raise ReferenceDataValidationError('Expected a document of the form {"conventions": [...]}')
    names = set(schema_names())
    for i, record in enumerate(records):
        family = record.get("family") if isinstance(record, Mapping) else None
        schema = family if family in names else "convention"
        found = violations(record, schema)
        if found:
            ident = record.get("convention_id", f"#{i}") if isinstance(record, Mapping) else f"#{i}"
            raise ReferenceDataValidationError(
                f"Convention {ident} does not match schema {schema!r} at {found[0].path}: {found[0].message}",
                schema=schema, path=f"$.conventions[{i}]", violations=found,
            )
    return tuple(records)


def _parse_text(text: str) -> Any:
    import json
    from decimal import Decimal

    return json.loads(text, parse_float=Decimal)


def example_provider(path: str = "examples/synthetic_conventions.json"):
    """A convention provider built from a bundled JSON or CSV file, ready for a registry."""
    if path.endswith(".csv"):
        from ..adapters.csv import CsvConventionProvider

        return CsvConventionProvider.from_csv_string(_DATA.read_text(path), provider_id=f"reference_data:{path}")
    from ..adapters.json import JsonConventionProvider

    return JsonConventionProvider.from_json_string(_DATA.read_text(path), provider_id=f"reference_data:{path}")
