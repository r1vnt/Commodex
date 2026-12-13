"""Event identifier types, deterministic ID generation, and correlation/chain identifiers."""

from __future__ import annotations

from ...specifications.identifiers import InstrumentId, _Identifier, _text
from ..enums import LifecycleEventType
from ..types import LifecycleEventId

__all__ = (
    "LifecycleEventId",
    "EventCorrelationId",
    "EventChainId",
    "EventSequenceNumber",
    "make_event_id",
    "normalise_event_id",
    "parse_event_id",
)


class EventCorrelationId(_Identifier):
    """Identifier grouping correlated scheduled, observed, and derived events."""

    __slots__ = ()


class EventChainId(_Identifier):
    """Identifier grouping a causal or supersession chain of lifecycle events."""

    __slots__ = ()


def EventSequenceNumber(value: int) -> int:
    """Validate a non-negative integer intra-day / intra-schedule event sequence number."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"EventSequenceNumber must be a non-negative int, got {value!r}")
    return value


def normalise_event_id(event_id: LifecycleEventId | str) -> LifecycleEventId:
    """Return a validated, whitespace-trimmed :class:`LifecycleEventId`."""
    return LifecycleEventId(event_id)


def make_event_id(
    instrument_id: InstrumentId | str,
    event_type: LifecycleEventType | str,
    *,
    discriminator: str | None = None,
) -> LifecycleEventId:
    """Construct a deterministic canonical event identifier."""
    inst = str(InstrumentId(instrument_id))
    ev_type = (
        event_type.value
        if isinstance(event_type, LifecycleEventType)
        else _text(str(event_type), "event_type").lower()
    )
    parts = ["EVT", inst, ev_type.upper()]
    if discriminator is not None:
        parts.append(_text(discriminator, "discriminator"))
    return LifecycleEventId(":".join(parts))


def parse_event_id(event_id: LifecycleEventId | str) -> tuple[str, ...]:
    """Split a colon-delimited canonical event identifier into non-empty components."""
    cleaned = str(normalise_event_id(event_id))
    return tuple(part for part in cleaned.split(":") if part)
