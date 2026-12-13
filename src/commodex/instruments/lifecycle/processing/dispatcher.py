"""Engine-local handler registration and deterministic dispatch."""

from ..events.base import to_canonical_event
from ...specifications.identifiers import _text
from .handlers import handle_event
from .types import EventHandler


def register_handler(engine, event_type: str, handler: EventHandler, *, replace=False):
    key = _text(event_type, "event_type")
    if not callable(handler):
        raise TypeError("Expected a callable event handler")
    with engine._lock:
        if key in engine._handlers and not replace:
            raise ValueError(f"Handler already registered for {key}")
        engine._handlers[key] = handler


def unregister_handler(engine, event_type: str):
    with engine._lock:
        return engine._handlers.pop(_text(event_type, "event_type"))


def dispatch(engine, context):
    handler = engine._handlers.get(context.event.event_type, handle_event)
    output = handler(context)
    if output is None:
        return None
    event = to_canonical_event(output)
    if event.event_id != context.event.event_id or event.instrument_id != context.event.instrument_id:
        raise ValueError("Handler changed event identity")
    if event.supersedes_event_id != context.event.supersedes_event_id:
        raise ValueError("Handler changed supersession scope")
    if event.payload.get("scheduled_event_id") != context.event.payload.get("scheduled_event_id"):
        raise ValueError("Handler changed scheduled event link")
    return event
