"""JSON file and string convention provider adapter."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from ..enums import ConventionFamily, SourceType
from ..types import ConventionSpec
from .base import (
    AdapterError,
    BaseConventionProvider,
    parse_convention_spec,
    serialize_convention_spec,
)

__all__ = [
    "JsonConventionProvider",
    "export_conventions_json",
]


def _extract_records(payload: Any) -> list[Mapping[str, Any]]:
    if isinstance(payload, list):
        if any(not isinstance(item, Mapping) for item in payload):
            raise AdapterError("JSON convention array must contain JSON objects")
        return list(payload)
    if isinstance(payload, Mapping):
        if "conventions" in payload:
            inner = payload["conventions"]
            if not isinstance(inner, list) or any(not isinstance(i, Mapping) for i in inner):
                raise AdapterError("'conventions' field must be a list of convention objects")
            return list(inner)
        return [payload]
    raise AdapterError("JSON convention document must be an object or array of objects")


def export_conventions_json(
    conventions: Iterable[ConventionSpec],
    path: Path | str,
    *,
    indent: int = 2,
    envelope: bool = True,
) -> Path:
    """Write ``conventions`` to ``path`` in canonical JSON format."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    ordered = sorted(conventions, key=lambda s: (str(s.convention_id), str(s.version)))
    serialized = [serialize_convention_spec(spec) for spec in ordered]
    payload: Any = {"conventions": serialized} if envelope else serialized
    target.write_text(json.dumps(payload, indent=indent, sort_keys=True) + "\n", encoding="utf-8")
    return target


class JsonConventionProvider(BaseConventionProvider):
    """Convention provider loading structured external JSON configurations.

    Supports a single JSON file, a directory of ``*.json`` files, or an in-memory JSON string.
    """

    def __init__(
        self,
        source: Path | str,
        *,
        provider_id: str | None = None,
        recursive: bool = False,
        default_source_type: SourceType = SourceType.EXTERNAL_PROVIDER,
    ) -> None:
        src_path = Path(source)
        super().__init__(provider_id or f"json:{src_path.name}")
        self._source_path = src_path

        files: list[Path]
        if src_path.is_dir():
            pattern = "**/*.json" if recursive else "*.json"
            files = sorted(src_path.glob(pattern))
        elif src_path.is_file():
            files = [src_path]
        else:
            raise AdapterError(f"JSON convention source does not exist: {src_path}")

        records: list[Mapping[str, Any]] = []
        for file_path in files:
            try:
                raw = json.loads(file_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise AdapterError(f"Invalid JSON in {file_path}: {exc}") from exc
            records.extend(_extract_records(raw))

        self._specs = self._parse_records(records, default_source_type=default_source_type)

    @classmethod
    def from_json_string(
        cls,
        content: str,
        *,
        provider_id: str = "json:inline",
        default_source_type: SourceType = SourceType.EXTERNAL_PROVIDER,
    ) -> JsonConventionProvider:
        """Construct a :class:`JsonConventionProvider` directly from a JSON string."""
        try:
            raw = json.loads(content)
        except json.JSONDecodeError as exc:
            raise AdapterError(f"Invalid JSON content: {exc}") from exc
        records = _extract_records(raw)
        instance = cls.__new__(cls)
        BaseConventionProvider.__init__(instance, provider_id)
        instance._source_path = None
        instance._specs = instance._parse_records(records, default_source_type=default_source_type)
        return instance

    def _parse_records(
        self,
        records: Iterable[Mapping[str, Any]],
        *,
        default_source_type: SourceType,
    ) -> tuple[ConventionSpec, ...]:
        parsed: dict[tuple[str, str], ConventionSpec] = {}
        for rec in records:
            spec = parse_convention_spec(
                rec,
                default_source_type=default_source_type,
                default_source_name=self.provider_id,
            )
            key = (str(spec.convention_id), str(spec.version))
            if key in parsed:
                raise AdapterError(f"Duplicate convention {spec.reference} in {self.provider_id!r}")
            parsed[key] = spec
        return tuple(parsed[k] for k in sorted(parsed))

    def list_conventions(
        self,
        *,
        family: ConventionFamily | None = None,
    ) -> tuple[ConventionSpec, ...]:
        if family is None:
            return self._specs
        target = ConventionFamily(family)
        return tuple(spec for spec in self._specs if spec.family == target)
