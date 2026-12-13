"""Scope keys to one instrument journal. Reusing a committed ID cannot change its facts."""

from ..events.base import get_event_class, has_event_occurred
from ..events.types import EventClass
from .types import ProcessingStatus


def check_duplicate(journal, event):
    prior = journal.committed.get(event.event_id)
    if prior is None:
        for item in journal.committed.values():
            reference = item.applied_event.payload.get("scheduled_event_id")
            if reference == event.event_id and get_event_class(event) == EventClass.SCHEDULED:
                if item.event.event_type == event.event_type and has_event_occurred(item.applied_event):
                    return ProcessingStatus.PREVIOUSLY_PROCESSED, "Schedule already confirmed"
                return ProcessingStatus.REJECTED, "Conflicting schedule ID"
        return None
    if event == prior.event or event == prior.applied_event:
        return ProcessingStatus.PREVIOUSLY_PROCESSED, "Already committed"
    return ProcessingStatus.REJECTED, "Event ID already committed with different contents"
