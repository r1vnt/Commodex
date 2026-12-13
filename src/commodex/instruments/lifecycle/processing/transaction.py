"""Single publication point for queue changes, state and immutable receipts."""

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

from ..state import InstrumentState
from ..events.base import has_event_occurred
from ..types import LifecycleEvent
from .types import ProcessingResult, ProcessingStatus as Status


@dataclass(frozen=True, slots=True)
class Journal:
    state: InstrumentState
    pending: Mapping[str, LifecycleEvent]
    committed: Mapping[str, ProcessingResult]

    @classmethod
    def start(cls, initial, events):
        queue = {}
        for event in events:
            if event.instrument_id != initial.instrument_id:
                raise ValueError("Schedule belongs to another instrument")
            if queue.setdefault(event.event_id, event) != event:
                raise ValueError("Conflicting scheduled event IDs")
        return cls(initial, MappingProxyType(queue), MappingProxyType({}))

    def publish(self, result):
        if result.status in (Status.REJECTED, Status.PREVIOUSLY_PROCESSED):
            return self
        pending = dict(self.pending)
        committed = self.committed
        if result.status == Status.PROCESSED:
            pending.pop(result.event_id, None)
            schedule_id = result.applied_event.payload.get("scheduled_event_id")
            if schedule_id and has_event_occurred(result.applied_event):
                pending.pop(schedule_id, None)
            committed = MappingProxyType({**committed, result.event_id: result})
        else:
            pending[result.event_id] = result.event
        return Journal(result.after, MappingProxyType(pending), committed)
