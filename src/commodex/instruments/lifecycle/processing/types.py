"""Public immutable processing contracts."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Mapping, Protocol

from ..state import InstrumentState
from ..types import LifecycleEvent, TemporalPoint


class ProcessingStatus(StrEnum):
    PROCESSED = "processed"
    DEFERRED = "deferred"
    BLOCKED = "blocked"
    REJECTED = "rejected"
    PREVIOUSLY_PROCESSED = "previously_processed"


@dataclass(frozen=True, slots=True)
class ProcessingContext:
    event: LifecycleEvent
    state: InstrumentState
    as_of: TemporalPoint
    facts: Mapping[str, object]


class EventHandler(Protocol):
    """Pure callback. Return a replayable event with the input ID, or None to defer."""

    def __call__(self, context: ProcessingContext) -> LifecycleEvent | None: ...


@dataclass(frozen=True, slots=True)
class ProcessingResult:
    event: LifecycleEvent
    status: ProcessingStatus
    before: InstrumentState
    after: InstrumentState
    reason: str = ""
    applied_event: LifecycleEvent | None = None
    as_of: TemporalPoint | None = None
    simulated: bool = False

    @property
    def event_id(self):
        return self.event.event_id
