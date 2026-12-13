"""Lossless deterministic serialisation for lifecycle events.

Preserves exact date-only precision (``"YYYY-MM-DD"`` -> ``datetime.date``)
versus timezone-aware timestamps (ISO 8601 UTC -> ``UTCTimestamp``), exact
``Decimal`` values, and canonical SHA-256 event fingerprints.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from hashlib import sha256
import json
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ..enums import TemporalPrecision
from ..types import LifecycleCondition, LifecycleEvent, LifecycleMetadata, TemporalPoint
from .base import to_canonical_event
from .types import TypedLifecycleEvent

__all__ = (
    "EVENT_SCHEMA_VERSION",
    "event_to_dict",
    "event_from_dict",
    "event_to_json",
    "event_from_json",
    "event_fingerprint",
)

EVENT_SCHEMA_VERSION = "1.0.0"


def _encode_temporal(value: TemporalPoint | None) -> dict[str, str] | None:
    if value is None:
        return None
    if type(value) is date:
        return {"kind": "date", "value": value.isoformat()}
    return {"kind": "timestamp", "value": value.isoformat()}


def _decode_temporal(raw: Any) -> TemporalPoint | None:
    if raw is None:
        return None
    if isinstance(raw, Mapping):
        kind = raw.get("kind")
        val = str(raw["value"])
        if kind == "date":
            return date.fromisoformat(val)
        if kind == "timestamp":
            if val.endswith("Z"):
                val = val[:-1] + "+00:00"
            return UTCTimestamp(datetime.fromisoformat(val))
        raise ValueError(f"Unsupported temporal kind: {kind!r}")
    if isinstance(raw, str):
        cleaned = raw.strip()
        if "T" not in cleaned and " " not in cleaned:
            return date.fromisoformat(cleaned)
        if cleaned.endswith("Z"):
            cleaned = cleaned[:-1] + "+00:00"
        return UTCTimestamp(datetime.fromisoformat(cleaned))
    raise TypeError(f"Unsupported serialised temporal value: {type(raw).__name__}")


def _encode_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("Non-finite Decimal cannot be serialised")
        return {"__decimal__": str(value)}
    if isinstance(value, Enum):
        return value.value
    if type(value) is date:
        return {"__date__": value.isoformat()}
    if isinstance(value, UTCTimestamp):
        return {"__timestamp__": value.isoformat()}
    if isinstance(value, Mapping):
        return {str(k): _encode_value(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (tuple, list)):
        return [_encode_value(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted(_encode_value(v) for v in value)
    raise TypeError(f"Unsupported event payload value type: {type(value).__name__}")


def _decode_value(raw: Any) -> Any:
    if isinstance(raw, Mapping):
        if len(raw) == 1:
            if "__decimal__" in raw:
                return Decimal(str(raw["__decimal__"]))
            if "__date__" in raw:
                return date.fromisoformat(str(raw["__date__"]))
            if "__timestamp__" in raw:
                val = str(raw["__timestamp__"])
                if val.endswith("Z"):
                    val = val[:-1] + "+00:00"
                return UTCTimestamp(datetime.fromisoformat(val))
        return {str(k): _decode_value(v) for k, v in raw.items()}
    if isinstance(raw, list):
        return tuple(_decode_value(v) for v in raw)
    return raw


def event_to_dict(event: LifecycleEvent | TypedLifecycleEvent) -> dict[str, Any]:
    """Serialise ``event`` into a lossless, deterministic JSON-compatible dictionary."""
    ev = to_canonical_event(event)
    return {
        "schema_version": EVENT_SCHEMA_VERSION,
        "event_id": str(ev.event_id),
        "instrument_id": str(ev.instrument_id),
        "event_type": ev.event_type.value if isinstance(ev.event_type, Enum) else str(ev.event_type),
        "status": ev.status.value if isinstance(ev.status, Enum) else str(ev.status),
        "scheduled_at": _encode_temporal(ev.scheduled_at),
        "effective_at": _encode_temporal(ev.effective_at),
        "occurred_at": _encode_temporal(ev.occurred_at),
        "published_at": _encode_temporal(ev.published_at),
        "recorded_at": _encode_temporal(ev.recorded_at),
        "processed_at": _encode_temporal(ev.processed_at),
        "precision": ev.precision.value if ev.precision is not None else None,
        "timezone": ev.timezone,
        "calendar_id": ev.calendar_id,
        "rule_id": ev.rule_id,
        "specification_version": str(ev.specification_version) if ev.specification_version is not None else None,
        "dependencies": [str(d) for d in ev.dependencies],
        "conditions": [
            {
                "condition_id": c.condition_id,
                "condition_type": c.condition_type,
                "description": c.description,
                "required": c.required,
                "satisfied": c.satisfied,
                "evaluated_at": _encode_temporal(c.evaluated_at),
                "parameters": _encode_value(c.parameters),
            }
            for c in ev.conditions
        ],
        "supersedes_event_id": str(ev.supersedes_event_id) if ev.supersedes_event_id is not None else None,
        "metadata": (
            {
                "source_type": ev.metadata.source_type,
                "provider_id": ev.metadata.provider_id,
                "description": ev.metadata.description,
                "tags": sorted(ev.metadata.tags),
                "attributes": _encode_value(ev.metadata.attributes),
            }
            if ev.metadata is not None
            else None
        ),
        "payload": _encode_value(ev.payload),
    }


def event_from_dict(data: Mapping[str, Any]) -> LifecycleEvent:
    """Reconstruct a :class:`LifecycleEvent` losslessly from :func:`event_to_dict` output."""
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping for event deserialisation")
    schema = data.get("schema_version", EVENT_SCHEMA_VERSION)
    if schema != EVENT_SCHEMA_VERSION:
        raise ValueError(f"Unsupported event schema_version: {schema!r}")

    conds = tuple(
        LifecycleCondition(
            condition_id=str(c["condition_id"]),
            condition_type=str(c["condition_type"]),
            description=str(c.get("description", "")),
            required=bool(c.get("required", True)),
            satisfied=c.get("satisfied"),
            evaluated_at=_decode_temporal(c.get("evaluated_at")),
            parameters=_decode_value(c.get("parameters") or {}),
        )
        for c in data.get("conditions", ())
    )

    raw_meta = data.get("metadata")
    meta = (
        LifecycleMetadata(
            source_type=raw_meta.get("source_type"),
            provider_id=raw_meta.get("provider_id"),
            description=str(raw_meta.get("description", "")),
            tags=frozenset(raw_meta.get("tags", ())),
            attributes=_decode_value(raw_meta.get("attributes") or {}),
        )
        if isinstance(raw_meta, Mapping)
        else None
    )

    return LifecycleEvent(
        event_id=str(data["event_id"]),
        instrument_id=str(data["instrument_id"]),
        event_type=str(data["event_type"]),
        status=str(data["status"]),
        scheduled_at=_decode_temporal(data.get("scheduled_at")),
        effective_at=_decode_temporal(data.get("effective_at")),
        occurred_at=_decode_temporal(data.get("occurred_at")),
        published_at=_decode_temporal(data.get("published_at")),
        recorded_at=_decode_temporal(data.get("recorded_at")),
        processed_at=_decode_temporal(data.get("processed_at")),
        precision=TemporalPrecision(data["precision"]) if data.get("precision") else None,
        timezone=data.get("timezone"),
        calendar_id=data.get("calendar_id"),
        rule_id=data.get("rule_id"),
        specification_version=data.get("specification_version"),
        dependencies=tuple(str(d) for d in data.get("dependencies", ())),
        conditions=conds,
        supersedes_event_id=data.get("supersedes_event_id"),
        metadata=meta,
        payload=_decode_value(data.get("payload") or {}),
    )


def event_to_json(event: LifecycleEvent | TypedLifecycleEvent) -> str:
    """Serialise ``event`` into canonical deterministic JSON."""
    return json.dumps(event_to_dict(event), sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def event_from_json(payload: str | bytes) -> LifecycleEvent:
    """Deserialise a :class:`LifecycleEvent` from JSON text or UTF-8 bytes."""
    text = payload.decode("utf-8") if isinstance(payload, bytes) else payload
    return event_from_dict(json.loads(text))


def event_fingerprint(event: LifecycleEvent | TypedLifecycleEvent) -> str:
    """Return the deterministic SHA-256 fingerprint of ``event``."""
    return sha256(event_to_json(event).encode("utf-8")).hexdigest()
