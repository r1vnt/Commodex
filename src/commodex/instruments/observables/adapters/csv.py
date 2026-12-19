"""CSV with explicit vendor column aliases and JSON cells for structured values."""

import csv
from io import StringIO
from pathlib import Path

from .json import _loads
from .mapping import MappingObservationAdapter
from .validation import AdapterError


def _records(text, columns, delimiter):
    reader = csv.DictReader(StringIO(text, newline=""), delimiter=delimiter, strict=True)
    headers = reader.fieldnames or ()
    if not headers or len(headers) != len(set(headers)) or any(not h.strip() for h in headers):
        raise AdapterError("Expected unique, non-empty CSV headers")
    for row in reader:
        if None in row or None in row.values():
            raise AdapterError(f"Wrong number of fields at line {reader.line_num}")
        record = {}
        for name, cell in row.items():
            field = columns.get(name, name)
            if field is None or not cell.strip():
                continue
            if field in record:
                raise AdapterError(f"Multiple CSV columns map to {field!r}")
            text = cell.strip()
            if field in {"metadata", "dimensions", "window", "observation_key", "provenance",
                         "observable_reference"} or (field in {"value", "quality"} and text.startswith(("{", "["))):
                record[field] = _loads(text)
            else:
                record[field] = text
        yield record


class CsvObservationAdapter(MappingObservationAdapter):
    def __init__(self, source, *, provider_id="csv", columns=None, delimiter=","):
        text = source.read() if hasattr(source, "read") else Path(source).read_text(encoding="utf-8-sig")
        try:
            super().__init__(_records(text, columns or {}, delimiter), provider_id=provider_id)
        except csv.Error as exc:
            raise AdapterError(f"Malformed CSV: {exc}") from exc

    @classmethod
    def from_csv_string(cls, text, **kwargs):
        return cls(StringIO(text), **kwargs)
