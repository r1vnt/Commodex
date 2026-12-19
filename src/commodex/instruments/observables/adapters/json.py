"""Decimal-preserving JSON import and export. Only known observation types are reconstructed."""

import json
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from ....core.calendar.types import DateRange, TimeInterval, UTCTimestamp
from ....core.units.types import PhysicalQuantity
from .mapping import MappingObservationAdapter
from .validation import AdapterError, validate_observations


def _encode(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (date, UTCTimestamp)):
        return value.isoformat()
    if isinstance(value, PhysicalQuantity):
        return dict(amount=str(value.magnitude), unit=str(value.units),
                    location=value.location, commodity_id=value.commodity_id)
    if isinstance(value, (DateRange, TimeInterval)):
        return dict(kind="date_range" if isinstance(value, DateRange) else "time_interval",
                    start=value.start.isoformat(), end=value.end.isoformat())
    if is_dataclass(value):
        return {f.name: getattr(value, f.name) for f in fields(value) if getattr(value, f.name) is not None}
    if isinstance(value, Mapping):
        return dict(value)
    raise TypeError(f"Unsupported JSON payload {type(value).__name__}")


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise AdapterError(f"Duplicate JSON field {key!r}")
        result[key] = value
    return result


def _invalid(value):
    raise AdapterError(f"Invalid JSON number {value}")


def _loads(text):
    try:
        return json.loads(text, parse_float=Decimal, parse_constant=_invalid, object_pairs_hook=_unique)
    except json.JSONDecodeError as exc:
        raise AdapterError(f"Invalid JSON: {exc}") from exc


def observations_to_json(observations):
    return json.dumps(validate_observations(observations), default=_encode, sort_keys=True, allow_nan=False)


def export_observations_json(observations, path):
    target = Path(path)
    target.write_text(observations_to_json(observations), encoding="utf-8")
    return target


class JsonObservationAdapter(MappingObservationAdapter):
    def __init__(self, source, *, provider_id="json", columns=None):
        text = source.read() if hasattr(source, "read") else Path(source).read_text(encoding="utf-8-sig")
        payload = _loads(text)
        if isinstance(payload, dict) and set(payload) == {"observations"}:
            payload = payload["observations"]
        if not isinstance(payload, (list, dict)):
            raise AdapterError("Expected an observation object or array")
        super().__init__(payload, provider_id=provider_id, columns=columns)

    @classmethod
    def from_json_string(cls, text, **kwargs):
        from io import StringIO
        return cls(StringIO(text), **kwargs)
