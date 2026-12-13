"""Lossless deterministic serialisation for lifecycles, schedules, events, and snapshots (Sections 26 & 30.4).

Preserves event identity, ordering, exact date vs. UTC timestamp precision,
``Decimal`` values, specification/schema versions, and deterministic SHA-256
content fingerprints without ever using ``pickle``.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from hashlib import sha256
import json
from typing import Any

from ...core.calendar.types import UTCTimestamp
from .base import BaseLifecycle, InstrumentLifecycle
from .enums import CalendarLifecycleState, LifecycleCompleteness
from .events.serialisation import (
    _decode_temporal,
    _encode_temporal,
    event_fingerprint,
    event_from_dict,
    event_to_dict,
)
from .exceptions import LifecycleSerialisationError
from .types import (
    LifecycleDependency,
    LifecycleEvent,
    LifecycleEventId,
    LifecycleSchedule,
    LifecycleSnapshot,
    LifecycleState,
    LifecycleTransition,
)
from .versioning import LIFECYCLE_SCHEMA_VERSION

__all__ = (
    "LifecycleSerialiser",
    "to_dict",
    "from_dict",
    "to_json",
    "from_json",
    "to_bytes",
    "from_bytes",
    "canonicalise",
    "content_hash",
    "schedule_to_dict",
    "schedule_from_dict",
    "lifecycle_to_dict",
    "lifecycle_from_dict",
    "snapshot_to_dict",
    "snapshot_from_dict",
)


def _transition_to_dict(t: LifecycleTransition) -> dict[str, Any]:
    return {
        "transition_id": t.transition_id,
        "lifecycle_id": str(t.lifecycle_id),
        "instrument_id": str(t.instrument_id),
        "from_state": str(t.from_state),
        "to_state": str(t.to_state),
        "trigger_event_id": str(t.trigger_event_id) if t.trigger_event_id is not None else None,
        "effective_at": _encode_temporal(t.effective_at),
        "occurred_at": _encode_temporal(t.occurred_at),
        "recorded_at": _encode_temporal(t.recorded_at),
        "reason": t.reason,
    }


def _transition_from_dict(data: Mapping[str, Any]) -> LifecycleTransition:
    return LifecycleTransition(
        transition_id=str(data["transition_id"]),
        lifecycle_id=str(data["lifecycle_id"]),
        instrument_id=str(data["instrument_id"]),
        from_state=str(data["from_state"]),
        to_state=str(data["to_state"]),
        trigger_event_id=data.get("trigger_event_id"),
        effective_at=_decode_temporal(data.get("effective_at")),
        occurred_at=_decode_temporal(data.get("occurred_at")),
        recorded_at=_decode_temporal(data.get("recorded_at")),  # type: ignore[arg-type]
        reason=str(data.get("reason") or ""),
    )


def _dependency_to_dict(d: LifecycleDependency) -> dict[str, Any]:
    return {
        "source_event_id": str(d.source_event_id),
        "target_event_id": str(d.target_event_id),
        "relationship": str(d.relationship),
        "required": d.required,
        "description": d.description,
    }


def _dependency_from_dict(data: Mapping[str, Any]) -> LifecycleDependency:
    return LifecycleDependency(
        source_event_id=str(data["source_event_id"]),
        target_event_id=str(data["target_event_id"]),
        relationship=data.get("relationship", "same_contract"),
        required=bool(data.get("required", data.get("is_mandatory", True))),
        description=str(data.get("description") or ""),
    )


def schedule_to_dict(schedule: LifecycleSchedule) -> dict[str, Any]:
    if not isinstance(schedule, LifecycleSchedule):
        raise LifecycleSerialisationError("Expected a LifecycleSchedule")
    return {
        "schema_version": LIFECYCLE_SCHEMA_VERSION,
        "object_type": "lifecycle_schedule",
        "schedule_id": schedule.schedule_id,
        "lifecycle_id": str(schedule.lifecycle_id),
        "instrument_id": str(schedule.instrument_id),
        "as_of": _encode_temporal(schedule.as_of),
        "specification_version": str(schedule.specification_version)
        if schedule.specification_version is not None
        else None,
        "completeness": str(schedule.completeness),
        "events": [event_to_dict(ev) for ev in schedule.events],
    }


def schedule_from_dict(data: Mapping[str, Any]) -> LifecycleSchedule:
    try:
        events = tuple(event_from_dict(e) for e in data.get("events", ()))
        return LifecycleSchedule(
            schedule_id=str(data["schedule_id"]),
            lifecycle_id=str(data["lifecycle_id"]),
            instrument_id=str(data["instrument_id"]),
            events=events,
            as_of=_decode_temporal(data.get("as_of")),  # type: ignore[arg-type]
            specification_version=data.get("specification_version"),
            completeness=LifecycleCompleteness(data.get("completeness", "complete")),
        )
    except Exception as exc:
        raise LifecycleSerialisationError(f"Failed to deserialise LifecycleSchedule: {exc}") from exc


def lifecycle_to_dict(lifecycle: BaseLifecycle) -> dict[str, Any]:
    if not isinstance(lifecycle, BaseLifecycle):
        raise LifecycleSerialisationError("Expected a BaseLifecycle")
    return {
        "schema_version": LIFECYCLE_SCHEMA_VERSION,
        "object_type": "instrument_lifecycle",
        "lifecycle_id": str(lifecycle.lifecycle_id),
        "instrument_id": str(lifecycle.instrument_id),
        "version": str(lifecycle.version),
        "initial_state": str(lifecycle.initial_state),
        "specification_version": str(lifecycle.specification_version)
        if lifecycle.specification_version is not None
        else None,
        "events": [event_to_dict(ev) for ev in lifecycle.events],
        "dependencies": [_dependency_to_dict(d) for d in lifecycle.get_dependencies()],
        "transitions": [_transition_to_dict(t) for t in lifecycle.transitions],
        "fingerprint": lifecycle.fingerprint(),
    }


def lifecycle_from_dict(data: Mapping[str, Any]) -> InstrumentLifecycle:
    try:
        events = tuple(event_from_dict(e) for e in data.get("events", ()))
        trans = tuple(_transition_from_dict(t) for t in data.get("transitions", ()))
        return InstrumentLifecycle(
            lifecycle_id=str(data["lifecycle_id"]),
            instrument_id=str(data["instrument_id"]),
            version=str(data.get("version", "1.0.0")),
            initial_state=data.get("initial_state", CalendarLifecycleState.ANNOUNCED),
            events=events,
            transitions=trans,
            specification_version=data.get("specification_version"),
        )
    except Exception as exc:
        raise LifecycleSerialisationError(f"Failed to deserialise InstrumentLifecycle: {exc}") from exc


def snapshot_to_dict(snapshot: LifecycleSnapshot) -> dict[str, Any]:
    if not isinstance(snapshot, LifecycleSnapshot):
        raise LifecycleSerialisationError("Expected a LifecycleSnapshot")
    st = snapshot.state
    return {
        "schema_version": LIFECYCLE_SCHEMA_VERSION,
        "object_type": "lifecycle_snapshot",
        "snapshot_id": snapshot.snapshot_id,
        "lifecycle_id": str(snapshot.lifecycle_id),
        "instrument_id": str(snapshot.instrument_id),
        "as_of": _encode_temporal(snapshot.as_of),
        "captured_at": _encode_temporal(snapshot.captured_at),
        "fingerprint": snapshot.fingerprint,
        "state": {
            "lifecycle_id": str(st.lifecycle_id),
            "instrument_id": str(st.instrument_id),
            "state": str(st.state),
            "as_of": _encode_temporal(st.as_of),
            "effective_at": _encode_temporal(st.effective_at),
            "entered_at": _encode_temporal(st.entered_at),
            "active_event_ids": [str(i) for i in st.active_event_ids],
            "completed_event_ids": [str(i) for i in st.completed_event_ids],
            "pending_event_ids": [str(i) for i in st.pending_event_ids],
            "specification_version": str(st.specification_version)
            if st.specification_version is not None
            else None,
        },
        "events": [event_to_dict(ev) for ev in snapshot.events],
    }


def snapshot_from_dict(data: Mapping[str, Any]) -> LifecycleSnapshot:
    try:
        st_data = data["state"]
        state = LifecycleState(
            lifecycle_id=str(st_data["lifecycle_id"]),
            instrument_id=str(st_data["instrument_id"]),
            state=str(st_data["state"]),
            as_of=_decode_temporal(st_data.get("as_of")),  # type: ignore[arg-type]
            effective_at=_decode_temporal(st_data.get("effective_at")),
            entered_at=_decode_temporal(st_data.get("entered_at")),
            active_event_ids=tuple(LifecycleEventId(i) for i in st_data.get("active_event_ids", ())),
            completed_event_ids=tuple(
                LifecycleEventId(i) for i in st_data.get("completed_event_ids", ())
            ),
            pending_event_ids=tuple(
                LifecycleEventId(i) for i in st_data.get("pending_event_ids", ())
            ),
            specification_version=st_data.get("specification_version"),
        )
        events = tuple(event_from_dict(e) for e in data.get("events", ()))
        return LifecycleSnapshot(
            snapshot_id=str(data["snapshot_id"]),
            lifecycle_id=str(data["lifecycle_id"]),
            instrument_id=str(data["instrument_id"]),
            state=state,
            as_of=_decode_temporal(data["as_of"]),  # type: ignore[arg-type]
            captured_at=_decode_temporal(data.get("captured_at")),  # type: ignore[arg-type]
            events=events,
            fingerprint=str(data["fingerprint"]),
        )
    except Exception as exc:
        raise LifecycleSerialisationError(f"Failed to deserialise LifecycleSnapshot: {exc}") from exc


def to_dict(
    obj: LifecycleEvent | LifecycleSchedule | BaseLifecycle | LifecycleSnapshot,
) -> dict[str, Any]:
    """Serialise any supported lifecycle object into a portable JSON-compatible dictionary."""
    if isinstance(obj, LifecycleEvent):
        d = event_to_dict(obj)
        d.setdefault("object_type", "lifecycle_event")
        return d
    if isinstance(obj, LifecycleSchedule):
        return schedule_to_dict(obj)
    if isinstance(obj, BaseLifecycle):
        return lifecycle_to_dict(obj)
    if isinstance(obj, LifecycleSnapshot):
        return snapshot_to_dict(obj)
    raise LifecycleSerialisationError(
        f"Unsupported lifecycle object type for serialisation: {type(obj).__name__}"
    )


def from_dict(data: Mapping[str, Any]) -> LifecycleEvent | LifecycleSchedule | InstrumentLifecycle | LifecycleSnapshot:
    """Reconstruct a lifecycle object from an allowlisted dictionary envelope."""
    if not isinstance(data, Mapping):
        raise LifecycleSerialisationError("Expected a mapping payload")
    obj_type = data.get("object_type")
    if obj_type == "instrument_lifecycle":
        return lifecycle_from_dict(data)
    if obj_type == "lifecycle_schedule":
        return schedule_from_dict(data)
    if obj_type == "lifecycle_snapshot":
        return snapshot_from_dict(data)
    if obj_type == "lifecycle_event" or "event_id" in data:
        return event_from_dict(data)
    raise LifecycleSerialisationError(f"Unsupported or missing object_type {obj_type!r}")


def canonicalise(
    obj: LifecycleEvent | LifecycleSchedule | BaseLifecycle | LifecycleSnapshot,
) -> str:
    """Produce deterministic canonical JSON suitable for hashing and exact comparisons."""
    return json.dumps(to_dict(obj), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def to_json(
    obj: LifecycleEvent | LifecycleSchedule | BaseLifecycle | LifecycleSnapshot,
    *,
    indent: int | None = 2,
) -> str:
    return json.dumps(to_dict(obj), indent=indent, sort_keys=True, ensure_ascii=False)


def from_json(text: str) -> LifecycleEvent | LifecycleSchedule | InstrumentLifecycle | LifecycleSnapshot:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise LifecycleSerialisationError(f"Malformed JSON payload: {exc}") from exc
    return from_dict(payload)


def to_bytes(
    obj: LifecycleEvent | LifecycleSchedule | BaseLifecycle | LifecycleSnapshot,
) -> bytes:
    return canonicalise(obj).encode("utf-8")


def from_bytes(raw: bytes) -> LifecycleEvent | LifecycleSchedule | InstrumentLifecycle | LifecycleSnapshot:
    if not isinstance(raw, (bytes, bytearray)):
        raise LifecycleSerialisationError("Expected bytes payload")
    return from_json(raw.decode("utf-8"))


def content_hash(
    obj: LifecycleEvent | LifecycleSchedule | BaseLifecycle | LifecycleSnapshot,
) -> str:
    """Return deterministic SHA-256 content digest for ``obj``."""
    if isinstance(obj, LifecycleEvent):
        return event_fingerprint(obj)
    return sha256(canonicalise(obj).encode("utf-8")).hexdigest()


class LifecycleSerialiser:
    """Stateless serialiser conforming to :class:`LifecycleSerialiserProtocol`."""

    def to_dict(self, obj: Any) -> dict[str, Any]:
        return to_dict(obj)

    def from_dict(self, data: Mapping[str, Any]) -> Any:
        return from_dict(data)

    def to_json(self, obj: Any, *, indent: int | None = 2) -> str:
        return to_json(obj, indent=indent)

    def from_json(self, text: str) -> Any:
        return from_json(text)
