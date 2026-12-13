"""Built-in handlers never manufacture observations from a forecast."""

from dataclasses import replace

from ..enums import LifecycleEventStatus as Status, LifecycleTriggerType as Trigger
from ..events.base import get_event_class
from ..events.types import EventClass
from .types import ProcessingContext

# Contractual milestones only. A due milestone cannot satisfy an occurrence dependency.
_TIME_MILESTONES = frozenset({
    "maturity", "expiry", "exercise_deadline", "pricing_start", "pricing_end",
    "payment_due", "last_trade", "trading_close",
})


def handle_event(context: ProcessingContext):
    event = context.event
    if event.status in (Status.PENDING, Status.DEFERRED, Status.PROJECTED):
        return None
    if get_event_class(event) != EventClass.SCHEDULED:
        return event
    if (event.event_type not in _TIME_MILESTONES
            or event.payload.get("trigger_type", Trigger.DATE_BASED) not in
            (Trigger.DATE_BASED, Trigger.TIME_BASED)):
        return None
    return replace(event, status=Status.DUE, effective_at=event.effective_at or event.scheduled_at)
