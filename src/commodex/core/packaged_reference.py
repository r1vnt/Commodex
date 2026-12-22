"""Read-only access to a package's bundled reference data: JSON schemas, examples, templates and manifests.

Several Commodex packages ship a ``reference_data`` folder laid out the same way::

    schemas/<name>.schema.json      JSON Schema (draft 2020-12), each with an ``$id``
    examples/ templates/ synthetic/ sample documents (JSON, or CSV)
    manifests/                      lists of the files above

:class:`PackagedReferenceData` serves one such folder. Schemas are loaded
once and handed out as copies, so callers can't change the cached ones.
Validation needs the optional ``jsonschema`` dependency
(``pip install commodex[schemas]``). Relative ``$ref`` links are resolved
only against the package's own schemas: no URI is ever fetched.

Numbers in JSON documents are parsed as :class:`~decimal.Decimal`, so the
values in reference data stay exact.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from decimal import Decimal
from functools import cached_property
from importlib.resources import files
from importlib.resources.abc import Traversable
from typing import Any

from .conventions.exceptions import CommodexError

__all__ = (
    "DOCUMENT_FOLDERS",
    "PackagedReferenceData",
    "ReferenceDataValidationError",
    "SchemaViolation",
)

DOCUMENT_FOLDERS = ("examples", "templates", "synthetic", "manifests")
_SUFFIXES = (".json", ".csv")


class ReferenceDataValidationError(CommodexError, ValueError):
    """A document does not match its schema, or a bundled file is missing or unreadable."""

    def __init__(self, message: str, *, schema: str | None = None, path: str | None = None,
                 violations: tuple[SchemaViolation, ...] = ()) -> None:
        super().__init__(message)
        self.schema = schema
        self.path = path
        self.violations = violations


@dataclass(frozen=True, slots=True)
class SchemaViolation:
    """One schema error: where in the document (a JSON path such as ``$.legs[0].currency``) and why."""

    path: str
    message: str


class PackagedReferenceData:
    """The ``reference_data`` folder of one package, given as its dotted package name."""

    def __init__(self, package: str) -> None:
        self.package = package

    @cached_property
    def _root(self) -> Traversable:
        return files(self.package)

    # ------------------------------------------------------------------ schemas

    @cached_property
    def _schemas(self) -> dict[str, dict[str, Any]]:
        folder = self._root.joinpath("schemas")
        if not folder.is_dir():
            return {}
        return {
            f.name.removesuffix(".schema.json"): json.loads(f.read_text(encoding="utf-8"))
            for f in sorted(folder.iterdir(), key=lambda t: t.name)
            if f.name.endswith(".schema.json")
        }

    def schema_names(self) -> tuple[str, ...]:
        """Schema names, sorted (``"product"`` for ``schemas/product.schema.json``)."""
        return tuple(self._schemas)

    def get_schema(self, name: str) -> dict[str, Any]:
        """A copy of schema ``name``. Unknown names raise ``KeyError`` listing the available ones."""
        try:
            return deepcopy(self._schemas[name])
        except KeyError:
            raise KeyError(f"No schema {name!r} in {self.package}; available: {', '.join(self._schemas)}") from None

    # ---------------------------------------------------------------- documents

    def document_names(self, folder: str | None = None) -> tuple[str, ...]:
        """Paths such as ``"examples/asian.json"``, sorted, from one folder or all of :data:`DOCUMENT_FOLDERS`."""
        folders = DOCUMENT_FOLDERS if folder is None else (folder,)
        out: list[str] = []
        for name in folders:
            if name not in DOCUMENT_FOLDERS:
                raise ValueError(f"folder must be one of {DOCUMENT_FOLDERS}, got {name!r}")
            d = self._root.joinpath(name)
            if d.is_dir():
                out += [f"{name}/{f.name}" for f in d.iterdir() if f.is_file() and f.name.endswith(_SUFFIXES)]
        return tuple(sorted(out))

    def _file(self, path: str) -> Traversable:
        parts = [p for p in path.replace("\\", "/").split("/") if p not in ("", ".")]
        if not parts or ".." in parts:
            raise ValueError(f"path must stay inside the reference data folder, got {path!r}")
        f = self._root.joinpath(*parts)
        if not f.is_file():
            raise FileNotFoundError(f"No file {path!r} in {self.package}")
        return f

    def read_text(self, path: str) -> str:
        return self._file(path).read_text(encoding="utf-8")

    def load(self, path: str) -> Any:
        """A bundled document: JSON as Python values (numbers as ``Decimal``), CSV as a tuple of row dicts."""
        text = self.read_text(path)
        if path.endswith(".csv"):
            return tuple(dict(row) for row in csv.DictReader(io.StringIO(text)))
        return json.loads(text, parse_float=Decimal)

    # --------------------------------------------------------------- validation

    @cached_property
    def _validators(self) -> dict[str, Any]:
        try:
            from jsonschema import Draft202012Validator, FormatChecker
            from referencing import Registry, Resource
        except ImportError as exc:  # pragma: no cover - depends on the environment
            raise ImportError("Schema validation needs jsonschema: pip install commodex[schemas]") from exc
        registry = Registry().with_resources(
            (s["$id"], Resource.from_contents(s)) for s in self._schemas.values() if "$id" in s
        )
        checker = FormatChecker()
        return {name: Draft202012Validator(s, registry=registry, format_checker=checker)
                for name, s in self._schemas.items()}

    def violations(self, document: Any, schema: str) -> tuple[SchemaViolation, ...]:
        """Every way ``document`` (parsed values or JSON text) breaks ``schema``, ordered by path."""
        if schema not in self._schemas:
            self.get_schema(schema)  # raises a helpful KeyError
        data = json.loads(document, parse_float=Decimal) if isinstance(document, (str, bytes)) else document
        errors = self._validators[schema].iter_errors(data)
        return tuple(sorted((SchemaViolation(e.json_path, e.message) for e in errors), key=lambda v: v.path))

    def validate(self, document: Any, schema: str) -> Any:
        """Return ``document`` (parsed, if given as text) when it matches ``schema``; raise otherwise."""
        data = json.loads(document, parse_float=Decimal) if isinstance(document, (str, bytes)) else document
        found = self.violations(data, schema)
        if found:
            first = found[0]
            raise ReferenceDataValidationError(
                f"Document does not match schema {schema!r} at {first.path}: {first.message}"
                + (f" (and {len(found) - 1} more)" if len(found) > 1 else ""),
                schema=schema, violations=found,
            )
        return data

    # ---------------------------------------------------------------- manifests

    def manifest_paths(self, manifest: str) -> tuple[str, ...]:
        """Every file a manifest mentions, as paths relative to the reference data folder.

        Paths are found anywhere in the manifest (any string ending in
        ``.json`` or ``.csv``), and may be written relative to the folder or,
        with ``../``, relative to the manifest itself.
        """
        found: list[str] = []
        base = manifest.rsplit("/", 1)[0] if "/" in manifest else ""

        def walk(node: Any) -> None:
            if isinstance(node, Mapping):
                for v in node.values():
                    walk(v)
            elif isinstance(node, (list, tuple)):
                for v in node:
                    walk(v)
            elif isinstance(node, str) and node.endswith(_SUFFIXES):
                found.append(_normalise(node, base))

        walk(self.load(manifest))
        return tuple(dict.fromkeys(found))

    def missing_files(self) -> tuple[str, ...]:
        """Files any manifest mentions that are not bundled; an empty tuple means every manifest is complete."""
        missing: list[str] = []
        for manifest in self.document_names("manifests"):
            for path in self.manifest_paths(manifest):
                try:
                    self._file(path)
                except (FileNotFoundError, ValueError):
                    missing.append(f"{manifest} -> {path}")
        return tuple(missing)

    def unlisted_files(self) -> tuple[str, ...]:
        """Bundled schemas and documents that no manifest mentions."""
        listed: set[str] = set()
        manifests = self.document_names("manifests")
        for manifest in manifests:
            listed.update(self.manifest_paths(manifest))
        bundled = [f"schemas/{n}.schema.json" for n in self._schemas]
        bundled += [p for p in self.document_names() if p not in manifests]
        return tuple(sorted(p for p in bundled if p not in listed))


def _normalise(path: str, base: str) -> str:
    parts: list[str] = []
    start = base.split("/") if path.startswith("../") and base else []
    for p in [*start, *path.replace("\\", "/").split("/")]:
        if p in ("", "."):
            continue
        if p == "..":
            if parts:
                parts.pop()
            continue
        parts.append(p)
    return "/".join(parts)

