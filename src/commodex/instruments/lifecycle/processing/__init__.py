"""Deterministic event processing. All operations also exist on ProcessingEngine."""

from .types import EventHandler, ProcessingContext, ProcessingResult, ProcessingStatus
from .engine import ProcessingEngine, process_event
from .batch import process_events
from .dispatcher import register_handler, unregister_handler
from .replay import replay_events, rebuild_state
from .scheduler import advance_to, evaluate_due_events, get_blocked_events, get_pending_events
from .simulation import simulate_event, simulate_lifecycle

__all__ = (
    "EventHandler", "ProcessingContext", "ProcessingEngine", "ProcessingResult", "ProcessingStatus",
    "process_event", "process_events", "advance_to", "evaluate_due_events", "simulate_event",
    "simulate_lifecycle", "replay_events", "rebuild_state", "get_pending_events",
    "get_blocked_events", "register_handler", "unregister_handler",
)
