"""CSV spreadsheet and vendor export convention provider adapter."""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from ..enums import ConventionFamily, SourceType
from ..types import ConventionSpec
from .base import AdapterError, BaseConventionProvider, parse_convention_spec

__all__ = [
    "CsvConventionProvider",
]


def _coerce_param_value(raw: str) -> Any:
    text = raw.strip()
    if text == "":
        return None
    if text.lower() in ("true", "false"):
        return text.lower() == "true"
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def _row_to_record(
    row: Mapping[str, str | None],
    column_mapping: Mapping[str, str],
) -> dict[str, Any]:
    mapped: dict[str, str] = {}
    for col, val in row.items():
        if col is None:
            continue
        canonical_col = column_mapping.get(col.strip(), col.strip())
        mapped[canonical_col] = (val or "").strip()

    parameters: dict[str, Any] = {}
    raw_params_json = mapped.get("parameters_json") or mapped.get("parameters")
    if raw_params_json:
        try:
            parsed_params = json.loads(raw_params_json)
        except json.JSONDecodeError as exc:
            raise AdapterError(f"Invalid JSON in parameters column: {raw_params_json!r}") from exc
        if not isinstance(parsed_params, Mapping):
            raise AdapterError("parameters_json column must decode to a JSON object")
        parameters.update(parsed_params)

    for col, val in mapped.items():
        if col.startswith("param.") and val != "":
            param_key = col[len("param.") :].strip()
            if param_key:
                parameters[param_key] = _coerce_param_value(val)

    record: dict[str, Any] = {
        "convention_id": mapped.get("convention_id", ""),
        "family": mapped.get("family", ""),
        "version": mapped.get("version") or "1",
        "parameters": parameters,
        "effective_from": mapped.get("effective_from") or None,
        "effective_to": mapped.get("effective_to") or None,
        "published_at": mapped.get("published_at") or None,
        "required_context": mapped.get("required_context") or "",
        "description": mapped.get("description") or "",
        "source_name": mapped.get("source_name") or None,
    }
    if mapped.get("source_type"):
        record["source_type"] = mapped["source_type"]
    return record


class CsvConventionProvider(BaseConventionProvider):
    """Convention provider loading spreadsheet and vendor CSV exports.

    Supports a JSON-encoded ``parameters_json`` column and/or flattened ``param.<key>`` columns.
    """

    def __init__(
        self,
        source: Path | str,
        *,
        provider_id: str | None = None,
        delimiter: str = ",",
        column_mapping: Mapping[str, str] | None = None,
        default_source_type: SourceType = SourceType.EXTERNAL_PROVIDER,
    ) -> None:
        src_path = Path(source)
        super().__init__(provider_id or f"csv:{src_path.name}")
        if not src_path.is_file():
            raise AdapterError(f"CSV convention source does not exist: {src_path}")
        content = src_path.read_text(encoding="utf-8-sig")
        self._specs = self._parse_csv(
            content,
            delimiter=delimiter,
            column_mapping=column_mapping or {},
            default_source_type=default_source_type,
        )

    @classmethod
    def from_csv_string(
        cls,
        content: str,
        *,
        provider_id: str = "csv:inline",
        delimiter: str = ",",
        column_mapping: Mapping[str, str] | None = None,
        default_source_type: SourceType = SourceType.EXTERNAL_PROVIDER,
    ) -> CsvConventionProvider:
        """Construct a :class:`CsvConventionProvider` directly from CSV text."""
        instance = cls.__new__(cls)
        BaseConventionProvider.__init__(instance, provider_id)
        instance._specs = instance._parse_csv(
            content,
            delimiter=delimiter,
            column_mapping=column_mapping or {},
            default_source_type=default_source_type,
        )
        return instance

    def _parse_csv(
        self,
        content: str,
        *,
        delimiter: str,
        column_mapping: Mapping[str, str],
        default_source_type: SourceType,
    ) -> tuple[ConventionSpec, ...]:
        reader = csv.DictReader(io.StringIO(content), delimiter=delimiter)
        if not reader.fieldnames:
            raise AdapterError("CSV convention source has no header row")

        parsed: dict[tuple[str, str], ConventionSpec] = {}
        for row_num, row in enumerate(reader, start=2):
            if not any((v or "").strip() for v in row.values()):
                continue
            try:
                rec = _row_to_record(row, column_mapping)
                spec = parse_convention_spec(
                    rec,
                    default_source_type=default_source_type,
                    default_source_name=self.provider_id,
                )
            except (AdapterError, ValueError, TypeError) as exc:
                raise AdapterError(f"CSV row {row_num} error: {exc}") from exc

            key = (str(spec.convention_id), str(spec.version))
            if key in parsed:
                raise AdapterError(f"Duplicate convention {spec.reference} at CSV row {row_num}")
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
