"""CSV specification provider adapter for flat spreadsheet and vendor exports."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

from ..base import ProductSpecification
from .base import AdapterError, BaseSpecificationAdapter, ProviderCategory, parse_specification_record

__all__ = ["CsvSpecificationAdapter"]

_JSON_SECTION_COLUMNS = frozenset(
    {
        "quotation",
        "quantity",
        "settlement",
        "lifecycle",
        "underlying",
        "delivery",
        "quality",
        "trading",
        "pricing",
        "currency",
        "contractual",
        "regulatory",
        "parameters",
        "metadata",
    }
)


def _row_to_record(row: dict[str, str], row_num: int) -> dict[str, Any]:
    record: dict[str, Any] = {}
    for key, val in row.items():
        if key is None:
            continue
        k = key.strip()
        if not k or val is None or not val.strip():
            continue
        v = val.strip()
        if k in _JSON_SECTION_COLUMNS:
            try:
                record[k] = json.loads(v)
            except json.JSONDecodeError as exc:
                raise AdapterError(f"Invalid JSON in CSV row {row_num} column {k!r}: {exc}") from exc
        else:
            record[k] = v
    return record


class CsvSpecificationAdapter(BaseSpecificationAdapter):
    """Loads flat tabular specification definitions from CSV files or strings."""

    def __init__(
        self,
        source: Path | str,
        *,
        provider_id: str | None = None,
        category: ProviderCategory | str = ProviderCategory.MARKET_DATA_VENDOR,
    ) -> None:
        src = Path(source)
        if not src.is_file():
            raise AdapterError(f"CSV specification file does not exist: {src}")
        super().__init__(provider_id or f"csv:{src.name}", category=category)
        self._specs = self._parse_csv_text(src.read_text(encoding="utf-8"))

    @classmethod
    def from_csv_string(
        cls,
        content: str,
        *,
        provider_id: str = "csv:inline",
        category: ProviderCategory | str = ProviderCategory.MARKET_DATA_VENDOR,
    ) -> CsvSpecificationAdapter:
        inst = cls.__new__(cls)
        BaseSpecificationAdapter.__init__(inst, provider_id, category=category)
        inst._specs = inst._parse_csv_text(content)
        return inst

    def _parse_csv_text(self, content: str) -> tuple[ProductSpecification, ...]:
        reader = csv.DictReader(io.StringIO(content))
        specs: list[ProductSpecification] = []
        for idx, row in enumerate(reader, start=2):
            rec = _row_to_record(row, idx)
            if rec:
                specs.append(parse_specification_record(rec, provider_id=self.provider_id))
        return tuple(sorted(specs, key=lambda s: (str(s.specification_id), str(s.version))))

    def list_specifications(self) -> tuple[ProductSpecification, ...]:
        return self._specs
