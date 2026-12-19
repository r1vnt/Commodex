"""Generic payoff state transition model ``s_{t+1} = g(s_t, x_t, a_t)`` and ``c_t = f(s_t, x_t, a_t)`` (Section 31.2)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any, Protocol

from ...specifications.identifiers import _text
from ..types import _freeze_mapping, _req_utc
from .base import StateOrigin
from .state import PayoffStateRecord

__all__ = (
    "StepInput",
    "StepTransitionOutcome",
    "StateTransitionProtocol",
    "CallableStateTransition",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class StepInput:
    """Single discrete step input ``(x_t, a_t)`` at timestamp ``timestamp``."""

    step_id: str
    timestamp: datetime
    observations: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    actions: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    origin: StateOrigin = StateOrigin.REALISED_LIFECYCLE
    lifecycle_event_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "step_id", _text(self.step_id, "step_id"))
        object.__setattr__(self, "timestamp", _req_utc(self.timestamp, "timestamp"))
        object.__setattr__(self, "observations", _freeze_mapping(self.observations, "observations"))
        object.__setattr__(self, "actions", _freeze_mapping(self.actions, "actions"))
        orig = self.origin if isinstance(self.origin, StateOrigin) else StateOrigin(str(self.origin))
        object.__setattr__(self, "origin", orig)
        if self.lifecycle_event_id is not None:
            object.__setattr__(self, "lifecycle_event_id", _text(self.lifecycle_event_id, "lifecycle_event_id"))


@dataclass(frozen=True, slots=True, kw_only=True)
class StepTransitionOutcome:
    """Exact output of one transition step: ``(s_t, s_{t+1}, c_t, terminated)``."""

    step_id: str
    step_index: int
    state_before: PayoffStateRecord
    state_after: PayoffStateRecord
    step_payoff: Decimal
    currency: str | None = None
    terminated: bool = False
    diagnostics: tuple[str, ...] = ()


class StateTransitionProtocol(Protocol):
    """Protocol for state transition models implementing ``(g, f)``."""

    def step(self, state_record: PayoffStateRecord, step_input: StepInput) -> StepTransitionOutcome: ...


@dataclass(frozen=True, slots=True, kw_only=True)
class CallableStateTransition:
    """Adapter wrapping pure transition function ``fn(s_t, x_t, a_t) -> (updates_dict, c_t, terminated)``."""

    transition_id: str
    transition_fn: Callable[
        [PayoffStateRecord, Mapping[str, Any], Mapping[str, Any]],
        tuple[Mapping[str, Any], Decimal, bool],
    ]
    currency: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "transition_id", _text(self.transition_id, "transition_id"))

    def step(self, state_record: PayoffStateRecord, step_input: StepInput) -> StepTransitionOutcome:
        updates, step_payoff, terminated = self.transition_fn(
            state_record,
            step_input.observations,
            step_input.actions,
        )
        next_origin = (
            state_record.origin
            if (state_record.is_realised and step_input.origin.is_realised)
            else (step_input.origin if not step_input.origin.is_realised else state_record.origin)
        )
        next_rec = state_record.with_updated_values(
            new_state_id=f"{state_record.state.state_id}:{step_input.step_id}",
            as_of=step_input.timestamp,
            updates=updates,
            origin=next_origin,
            lifecycle_event_id=step_input.lifecycle_event_id,
        )
        return StepTransitionOutcome(
            step_id=step_input.step_id,
            step_index=next_rec.state.step_index,
            state_before=state_record,
            state_after=next_rec,
            step_payoff=step_payoff,
            currency=self.currency,
            terminated=terminated,
        )
