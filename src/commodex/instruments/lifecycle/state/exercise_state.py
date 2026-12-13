"""Check the contractual window using the lifecycle boundary policies."""

from .types import InstrumentState


def is_exercisable(state: InstrumentState, *, at=None) -> bool:
    return (
        state.record == "active" and state.contractual != "terminated"
        and state.exercise == "eligible"
        and (state.exercise_window is None or (at is not None and state.exercise_window.contains(at)))
    )
