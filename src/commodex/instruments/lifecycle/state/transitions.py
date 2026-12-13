"""Per-dimension transitions. No ordering is imposed across unrelated dimensions."""

from dataclasses import replace

from ..types import LifecycleEvent, _temporal_point
from .enums import STATE_TYPES, StateDimension
from .guards import check_guards
from .types import InstrumentState

_EDGES = {
    "contractual": {"created": ("effective", "terminated"), "effective": ("matured", "terminated"),
                    "matured": ("terminated",)},
    "listing": {"unlisted": ("listed",), "listed": ("suspended", "delisted"),
                "suspended": ("listed", "delisted"), "delisted": ("listed",)},
    "trading": {"pre_trading": ("open", "close_only", "closed", "terminated"),
                "open": ("close_only", "suspended", "closed", "terminated"),
                "close_only": ("suspended", "closed", "terminated"),
                "suspended": ("open", "close_only", "closed", "terminated"),
                "closed": ("open", "close_only", "terminated")},
    "exercise": {"pending": ("eligible", "exercised", "lapsed"), "eligible": ("exercised", "lapsed"),
                 "lapsed": ("exercised",)},
    "pricing": {"not_started": ("in_progress", "provisional", "finalised"),
                "in_progress": ("provisional", "finalised"), "provisional": ("finalised",)},
    "delivery": {"pending": ("in_progress", "partial", "complete"),
                 "in_progress": ("partial", "complete"), "partial": ("complete",)},
    "settlement": {"pending": ("provisional", "due", "partial", "complete"),
                   "provisional": ("due", "partial", "complete"), "due": ("partial", "complete"),
                   "partial": ("complete",)},
    "payment": {"pending": ("due", "partial", "overdue", "paid"),
                "due": ("partial", "overdue", "paid"), "partial": ("overdue", "paid"),
                "overdue": ("partial", "paid")},
    "obligation": {"contingent": ("outstanding", "discharged"),
                   "outstanding": ("discharged",), "discharged": ("contingent", "outstanding")},
    "record": {"active": ("superseded", "archived")},
}


def validate_transition(state: InstrumentState, dimension, target, *, at=None, **evidence) -> None:
    dimension = StateDimension(dimension)
    target = STATE_TYPES[dimension](target)
    current = getattr(state, dimension)
    if target not in _EDGES[dimension].get(current, ()):
        raise ValueError(f"Invalid {dimension} transition from {current} to {target}")
    check_guards(state, dimension, target, _temporal_point(at, "at"), evidence)


def can_transition(state, dimension, target, **context) -> bool:
    try:
        validate_transition(state, dimension, target, **context)
    except (TypeError, ValueError):
        return False
    return True


def _options(state, dimension, allowed, context):
    dimension = StateDimension(dimension)
    return tuple(t for t in STATE_TYPES[dimension] if t != getattr(state, dimension)
                 and can_transition(state, dimension, t, **context) == allowed)


def get_allowed_transitions(state, dimension, **context):
    return _options(state, dimension, True, context)


def get_blocked_transitions(state, dimension, **context):
    return _options(state, dimension, False, context)


def apply_transition(state, dimension, target, **context) -> InstrumentState:
    validate_transition(state, dimension, target, **context)
    return replace(state, **{StateDimension(dimension).value: target})


def transition_event(instrument_id, dimension, target, *, event_id, occurred_at,
                     recorded_at=None, supersedes_event_id=None, **evidence):
    """Create an explicit, replayable transition when a domain event is unavailable."""
    dimension = StateDimension(dimension)
    return LifecycleEvent(
        instrument_id=instrument_id, event_id=event_id, event_type="state_transition",
        status="completed", occurred_at=occurred_at, recorded_at=recorded_at,
        supersedes_event_id=supersedes_event_id,
        payload={"dimension": dimension.value, "target": STATE_TYPES[dimension](target).value,
                 "evidence": evidence},
    )
