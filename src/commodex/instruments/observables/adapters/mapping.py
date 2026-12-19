"""Parse typed records or flat vendor rows with explicit source-to-field mappings."""

from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import re

from pint.errors import PintError

from ....core.calendar.exceptions import CommodityCalendarError
from ....core.calendar.lifecycle.types import EventReference
from ....core.calendar.types import DateRange, TimeInterval
from ....core.units.exceptions import CommodityUnitError
from ....core.units.types import PhysicalQuantity
from ...lifecycle.types import LifecycleEventId
from ..enums import ObservationValueType as Kind
from ..types import (
    ObservableReference, Observation, ObservationKey, ObservationMetadata, ObservationProvenance,
    ObservationQuality, ObservationSeries, ObservationValue, ObservationWindow,
)
from .memory import MemoryObservationAdapter
from .validation import AdapterError

_TIMES = ("observed_at", "calculated_at", "published_at", "available_at",
          "received_at", "recorded_at", "revised_at")


def _time(value):
    if isinstance(value, str):
        if re.search(r"[.,]\d{6}\d*[1-9]", value):
            raise AdapterError("Sub-microsecond precision cannot be represented without loss")
        return datetime.fromisoformat(value)
    if hasattr(value, "to_pydatetime"):
        if getattr(value, "nanosecond", 0):
            raise AdapterError("Sub-microsecond precision cannot be represented without loss")
        return value.to_pydatetime()
    return value


def _boundary(value):
    if isinstance(value, str) and len(value) == 10:
        return date.fromisoformat(value)
    return _time(value)


def _window(value):
    if not isinstance(value, Mapping):
        return value
    data = dict(value)
    cls = {"window": ObservationWindow, "date_range": DateRange,
           "time_interval": TimeInterval}[data.pop("kind", "window")]
    return cls(start=_boundary(data.pop("start")), end=_boundary(data.pop("end")), **data)


def _key(data):
    if isinstance(data, ObservationKey):
        return data
    fields = dict(data)
    if fields.get("observation_date") is not None:
        day = fields["observation_date"]
        if isinstance(day, datetime):
            if day.tzinfo is not None or day.time() != datetime.min.time() or getattr(day, "nanosecond", 0):
                raise AdapterError("Use instant for a timestamp with time or timezone information")
            day = day.date()
        fields["observation_date"] = _boundary(day)
    if fields.get("instant") is not None:
        fields["instant"] = _time(fields["instant"])
    if fields.get("window") is not None:
        fields["window"] = _window(fields["window"])
    return ObservationKey(**fields)


def _decimal(value):
    if isinstance(value, bool):
        raise TypeError("A boolean cannot be a decimal observation")
    return Decimal(str(value))


def _value(data):
    if isinstance(data, ObservationValue):
        return data
    fields = dict(data)
    kind = Kind(fields.pop("value_type"))
    value = fields.pop("value")
    if kind in (Kind.DECIMAL, Kind.MONETARY_AMOUNT, Kind.RATE):
        value = _decimal(value)
    elif kind is Kind.INTEGER and isinstance(value, str):
        value = int(value)
    elif kind is Kind.BOOLEAN and isinstance(value, str):
        value = {"true": True, "false": False}[value.lower()]
    elif kind is Kind.QUANTITY and not isinstance(value, PhysicalQuantity):
        params = dict(value) if isinstance(value, Mapping) else {"amount": value}
        if "unit" in fields:
            if "unit" in params:
                raise AdapterError("Duplicate quantity unit")
            params["unit"] = fields.pop("unit")
        value = PhysicalQuantity(_decimal(params.pop("amount")), params.pop("unit"), **params)
    elif kind in (Kind.VECTOR, Kind.RANGE):
        if not isinstance(value, (list, tuple)):
            raise TypeError("Expected a numerical array")
        value = tuple(map(_decimal, value))
    elif kind in (Kind.COMPOSITION, Kind.RECORD):
        if not isinstance(value, Mapping):
            raise TypeError("Expected named components")
        convert = _decimal if kind is Kind.COMPOSITION else _value
        value = {name: convert(item) for name, item in value.items()}
    elif kind is Kind.INTERVAL:
        value = _window(value)
    elif kind is Kind.EVENT_REFERENCE:
        value = EventReference(**value) if isinstance(value, Mapping) else LifecycleEventId(value)
    elif kind is Kind.TIME_SERIES and isinstance(value, Mapping):
        value = ObservationSeries(
            observable_reference=ObservableReference(**value["observable_reference"]),
            observations=tuple(parse_observation_record(row) for row in value["observations"]),
        )
    return ObservationValue(value_type=kind, value=value, **fields)


def _take(row, names):
    return {name: row.pop(name) for name in names if name in row}


def _decode(row):
    if "observable_reference" not in row:
        fields = _take(row, ("observable_id", "observation_type", "provider_id", "version",
                             "benchmark_id", "calendar_id"))
        row["observable_reference"] = ObservableReference(**fields)
    elif isinstance(row["observable_reference"], Mapping):
        row["observable_reference"] = ObservableReference(**row["observable_reference"])

    if "observation_key" not in row:
        row["observation_key"] = _take(row, ("observation_date", "instant", "window", "precision", "dimensions"))
    row["observation_key"] = _key(row["observation_key"])
    for field in _TIMES:
        if field in row:
            row[field] = _time(row[field])
    for field in ("effective_from", "effective_to"):
        if field in row:
            row[field] = _boundary(row[field])

    if "source_id" in row:
        if "provenance" in row:
            raise AdapterError("Conflicting provenance fields")
        row["provenance"] = _take(row, ("source_id", "source_record_id", "provider_version"))
    if isinstance(row.get("metadata"), Mapping):
        meta = dict(row["metadata"])
        if isinstance(meta.get("provenance"), Mapping):
            meta["provenance"] = ObservationProvenance(**meta["provenance"])
        row["metadata"] = ObservationMetadata(**meta)
    if isinstance(row.get("quality"), str):
        row["quality"] = ObservationQuality(status=row["quality"])
    for name, cls in (("provenance", ObservationProvenance), ("quality", ObservationQuality)):
        if isinstance(row.get(name), Mapping):
            row[name] = cls(**row[name])

    raw = row.pop("value", None)
    spec = _take(row, ("value_type", "unit", "currency", "basis"))
    if raw is None:
        value = None
    elif spec or not isinstance(raw, (Mapping, ObservationValue)):
        spec.setdefault("value_type", "decimal")
        value = _value(dict(spec, value=raw))
    else:
        value = _value(raw)
    return Observation(**row, value=value)


def parse_observation_record(record, *, columns=None):
    """Accept an Observation, structured wire record or flat row. Never invent an ID or timestamp."""
    if isinstance(record, Observation):
        return record
    if not isinstance(record, Mapping):
        raise AdapterError("Expected an observation mapping")
    row = {}
    for name, value in record.items():
        target = (columns or {}).get(name, name)
        if target is None:
            continue
        if target in row:
            raise AdapterError(f"Multiple columns map to {target!r}")
        row[target] = value
    try:
        return _decode(row)
    except (KeyError, TypeError, ValueError, InvalidOperation, CommodityCalendarError,
            CommodityUnitError, PintError) as exc:
        raise AdapterError(f"Invalid observation {row.get('observation_id', '?')!r}: {exc}") from exc


def _rows(mapping, columns):
    if not isinstance(mapping, Mapping):
        yield from mapping
    elif any((columns or {}).get(name, name) == "observation_id" for name in mapping):
        yield mapping
    else:
        for identity, item in mapping.items():
            if isinstance(item, Mapping):
                item = {"observation_id": identity, **item}
            if isinstance(item, Observation):
                actual = item.observation_id
            elif isinstance(item, Mapping):
                actual = item["observation_id"]
            else:
                raise AdapterError("Expected mapping values to be observations")
            if actual != identity:
                raise AdapterError("Mapping key conflicts with observation ID")
            yield item


class MappingObservationAdapter(MemoryObservationAdapter):
    """Input is a record, an ID-keyed mapping or an iterable of rows."""

    def __init__(self, mapping, *, provider_id="mapping", columns=None):
        def parse():
            for index, item in enumerate(_rows(mapping, columns), 1):
                try:
                    yield parse_observation_record(item, columns=columns)
                except AdapterError as exc:
                    raise AdapterError(f"Row {index}: {exc}") from exc
        super().__init__(parse(), provider_id=provider_id)
