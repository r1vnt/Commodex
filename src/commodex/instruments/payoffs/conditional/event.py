"""Event-dependent and state-dependent discrete contractual conditions (Section 30.1)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ...specifications.identifiers import _text
from .base import ConditionEvaluation, TruthValue, resolve_condition_value

__all__ = (
    "EventCondition",
    "StateCondition",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class EventCondition:
    """Checks an externally confirmed discrete contractual event without coercing missing events to False."""

    event_key: str
    expected_occurred: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "event_key", _text(self.event_key, "event_key"))
        if not isinstance(self.expected_occurred, bool):
            raise TypeError("expected_occurred must be a bool")

    def get_required_keys(self) -> tuple[str, ...]:
        return (self.event_key,)

    def evaluate_condition(self, context: Any) -> ConditionEvaluation:
        raw, found = resolve_condition_value(context, self.event_key)
        if not found or raw is None:
            return ConditionEvaluation(
                truth_value=TruthValue.UNKNOWN,
                unresolved_keys=(self.event_key,),
                detail=f"Event {self.event_key!r} unconfirmed",
            )
        if not isinstance(raw, bool):
            raise TypeError(f"Event {self.event_key!r} must be a bool (got {type(raw).__name__})")
        matched = raw is self.expected_occurred
        return ConditionEvaluation(
            truth_value=TruthValue.TRUE if matched else TruthValue.FALSE,
            detail=f"event[{self.event_key}]={raw}",
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class StateCondition:
    """Checks an explicit contractual state attribute or key against an expected value.

    Never coerces missing state or missing state key to ``FALSE``; yields ``TruthValue.UNKNOWN``.
    """

    state_key: str
    expected_value: Any

    def __post_init__(self) -> None:
        object.__setattr__(self, "state_key", _text(self.state_key, "state_key"))

    def get_required_keys(self) -> tuple[str, ...]:
        return (self.state_key,)

    def evaluate_condition(self, context: Any) -> ConditionEvaluation:
        raw, found = resolve_condition_value(context, self.state_key, prefer_state=True)
        if not found or raw is None:
            return ConditionEvaluation(
                truth_value=TruthValue.UNKNOWN,
                unresolved_keys=(self.state_key,),
                detail=f"State {self.state_key!r} unavailable",
            )
        matched = raw == self.expected_value
        return ConditionEvaluation(
            truth_value=TruthValue.TRUE if matched else TruthValue.FALSE,
            detail=f"state[{self.state_key}]={raw!r} == {self.expected_value!r} -> {matched}",
        )
