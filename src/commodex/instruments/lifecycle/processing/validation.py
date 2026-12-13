"""Processing-specific checks around canonical lifecycle event validation."""

from ..enums import LifecycleEventStatus as Status
from ..events.base import get_event_class
from ..events.types import EventClass
from ..events.validation import validate_event
from ..types import _temporal_point


def cutoff(value):
    at = _temporal_point(value, "as_of")
    if at is None:
        raise ValueError("An explicit processing time is required")
    return at


def validate_input(event, instrument_id):
    if event.instrument_id != instrument_id:
        raise ValueError("Event belongs to another instrument")
    if event.status in (Status.CANCELLED, Status.SUPERSEDED, Status.NOT_APPLICABLE):
        raise ValueError("Inactive event cannot be processed")
    # The state package's explicit transitions carry their own evidence.
    if event.event_type == "state_transition":
        if event.occurred_at is None or event.status != Status.COMPLETED:
            raise ValueError("An explicit transition must be completed and dated")
    else:
        validate_event(event).raise_if_invalid()


def validate_output(event, instrument_id):
    validate_input(event, instrument_id)
    if event.status not in (Status.OCCURRED, Status.COMPLETED, Status.PARTIALLY_COMPLETED,
                            Status.CONFIRMED, Status.FAILED, Status.DUE):
        raise ValueError("Handler did not produce a processable event")
    if get_event_class(event) == EventClass.SCHEDULED and event.status != Status.DUE:
        raise ValueError("A schedule is not evidence of performance")
    if event.occurred_at is None and event.effective_at is None:
        raise ValueError("Missing event occurrence or effective time")
