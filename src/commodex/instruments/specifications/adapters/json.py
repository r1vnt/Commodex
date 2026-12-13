"""JSON file, directory, and string specification provider adapter."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
import json
from pathlib import Path
from typing import Any

from ..base import ProductSpecification
from ..serialisation import export_specifications
from .base import AdapterError, BaseSpecificationAdapter, ProviderCategory, parse_specification_record

__all__ = [
    "JsonSpecificationAdapter",
    "export_specifications_json",
]


def _extract_records(payload: Any) -> list[Mapping[str, Any]]:
    if isinstance(payload, list):
        if any(not isinstance(item, Mapping) for item in payload):
            raise AdapterError("JSON specification list must contain JSON objects")
        return list(payload)
    if isinstance(payload, Mapping):
        if "specifications" in payload and isinstance(payload["specifications"], list):
            inner = payload["specifications"]
            if any(not isinstance(i, Mapping) for i in inner):
                raise AdapterError("'specifications' field must contain JSON objects")
            return list(inner)
        return [payload]
    raise AdapterError("JSON specification document must be an object or array of objects")


def export_specifications_json(
    specifications: Iterable[ProductSpecification],
    path: Path | str,
    *,
    indent: int = 2,
) -> Path:
    """Export specifications to a canonical JSON file."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    bundle = export_specifications(specifications)
    target.write_text(json.dumps(bundle, indent=indent, sort_keys=True) + "\n", encoding="utf-8")
    return target


class JsonSpecificationAdapter(BaseSpecificationAdapter):
    """Loads structured external specification definitions from JSON files, directories, or strings."""

    def __init__(
        self,
        source: Path | str,
        *,
        provider_id: str | None = None,
        recursive: bool = False,
        category: ProviderCategory | str = ProviderCategory.USER_CONFIGURATION,
    ) -> None:
        src = Path(source)
        super().__init__(provider_id or f"json:{src.name}", category=category)
        if src.is_dir():
            files = sorted(src.glob("**/*.json" if recursive else "*.json"))
        elif src.is_file():
            files = [src]
        else:
            raise AdapterError(f"JSON specification source does not exist: {src}")

        specs: list[ProductSpecification] = []
        for file_path in files:
            try:
                raw = json.loads(file_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise AdapterError(f"Invalid JSON in {file_path}: {exc}") from exc
            for rec in _extract_records(raw):
                specs.append(parse_specification_record(rec, provider_id=self.provider_id))
        self._specs = tuple(sorted(specs, key=lambda s: (str(s.specification_id), str(s.version))))

    @classmethod
    def from_json_string(
        cls,
        content: str,
        *,
        provider_id: str = "json:inline",
        category: ProviderCategory | str = ProviderCategory.USER_CONFIGURATION,
    ) -> JsonSpecificationAdapter:
        try:
            raw = json.loads(content)
        except json.JSONDecodeError as exc:
            raise AdapterError(f"Invalid JSON string: {exc}") from exc
        inst = cls.__new__(cls)
        BaseSpecificationAdapter.__init__(inst, provider_id, category=category)
        specs = [parse_specification_record(rec, provider_id=provider_id) for rec in _extract_records(raw)]
        inst._specs = tuple(sorted(specs, key=lambda s: (str(s.specification_id), str(s.version))))
        return inst

    def list_specifications(self) -> tuple[ProductSpecification, ...]:
        return self._specs
