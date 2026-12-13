"""Immutable history. Each accepted change returns a new machine."""

from dataclasses import dataclass, field

from ..types import LifecycleEvent
from .derivation import derive_state
from .transitions import transition_event
from .types import InstrumentState


@dataclass(frozen=True, slots=True)
class InstrumentStateMachine:
    initial: InstrumentState
    events: tuple[LifecycleEvent, ...] = ()
    _current: InstrumentState = field(init=False, repr=False)

    def __post_init__(self):
        if not isinstance(self.initial, InstrumentState):
            raise TypeError("Expected an InstrumentState baseline")
        events = tuple(self.events)
        object.__setattr__(self, "events", events)
        object.__setattr__(self, "_current", derive_state(self.initial, events))

    def get_state(self) -> InstrumentState:
        return self._current

    def get_state_as_of(self, as_of) -> InstrumentState:
        if as_of is None:
            raise ValueError("Supply a historical cutoff")
        return derive_state(self.initial, self.events, as_of=as_of)

    def apply_event(self, event: LifecycleEvent):
        if event in self.events:
            return self
        return InstrumentStateMachine(self.initial, (*self.events, event))

    def apply_transition(self, dimension, target, *, event_id, occurred_at, **terms):
        event = transition_event(self.initial.instrument_id, dimension, target,
                                 event_id=event_id, occurred_at=occurred_at, **terms)
        return self.apply_event(event)


def get_state(machine: InstrumentStateMachine) -> InstrumentState:
    return machine.get_state()


def get_state_as_of(machine: InstrumentStateMachine, as_of) -> InstrumentState:
    return machine.get_state_as_of(as_of)
