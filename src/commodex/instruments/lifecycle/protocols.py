"""Structural typing protocols for Commodex instrument lifecycles (Section 26.2).

Uses small, capability-specific runtime-checkable ``Protocol`` interfaces
consistent with :mod:`commodex.instruments.specifications.protocols`.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime
from typing import Any, Protocol, runtime_checkable

from ...core.calendar.types import UTCTimestamp
from .types import (
    LifecycleContext,
    LifecycleDependency,
    LifecycleEvent,
    LifecycleRule,
    LifecycleSchedule,
    LifecycleSnapshot,
    LifecycleState,
    LifecycleTransition,
    TemporalPoint,
)

__all__ = (
    "LifecycleProtocol",
    "LifecycleEventProtocol",
    "LifecycleRuleProtocol",
    "LifecycleScheduleProtocol",
    "LifecycleScheduleGeneratorProtocol",
    "LifecycleStateProtocol",
    "LifecycleStateMachineProtocol",
    "LifecycleTransitionProtocol",
    "LifecycleTransitionGuardProtocol",
    "LifecycleEventHandlerProtocol",
    "LifecycleProcessorProtocol",
    "LifecycleTriggerProtocol",
    "LifecycleConditionProtocol",
    "LifecycleProfileProtocol",
    "LifecycleProviderProtocol",
    "LifecycleEventProviderProtocol",
    "LifecycleHistoryProviderProtocol",
    "LifecycleValidatorProtocol",
    "LifecycleResolverProtocol",
    "LifecycleSerialiserProtocol",
    "LifecycleSnapshotProtocol",
    "ALL_LIFECYCLE_PROTOCOLS",
)


@runtime_checkable
class LifecycleEventProtocol(Protocol):
    @property
    def event_id(self) -> Any: ...

    @property
    def instrument_id(self) -> Any: ...

    @property
    def event_type(self) -> Any: ...

    @property
    def status(self) -> Any: ...


@runtime_checkable
class LifecycleRuleProtocol(Protocol):
    @property
    def rule_id(self) -> str: ...

    @property
    def event_type(self) -> Any: ...


@runtime_checkable
class LifecycleScheduleProtocol(Protocol):
    @property
    def schedule_id(self) -> str: ...

    @property
    def instrument_id(self) -> Any: ...

    @property
    def events(self) -> tuple[LifecycleEvent, ...]: ...


@runtime_checkable
class LifecycleScheduleGeneratorProtocol(Protocol):
    def generate(
        self,
        *,
        specification: Any = None,
        context: LifecycleContext | None = None,
    ) -> LifecycleSchedule: ...


@runtime_checkable
class LifecycleStateProtocol(Protocol):
    @property
    def instrument_id(self) -> Any: ...

    @property
    def state(self) -> Any: ...


@runtime_checkable
class LifecycleTransitionProtocol(Protocol):
    @property
    def transition_id(self) -> str: ...

    @property
    def from_state(self) -> Any: ...

    @property
    def to_state(self) -> Any: ...


@runtime_checkable
class LifecycleTransitionGuardProtocol(Protocol):
    def __call__(
        self,
        current_state: Any,
        transition: LifecycleTransitionProtocol,
        context: LifecycleContext | None = None,
    ) -> bool: ...


@runtime_checkable
class LifecycleStateMachineProtocol(Protocol):
    def can_transition(self, from_state: Any, to_state: Any) -> bool: ...

    def apply_transition(self, current_state: Any, transition: Any) -> Any: ...


@runtime_checkable
class LifecycleTriggerProtocol(Protocol):
    @property
    def trigger_id(self) -> str: ...

    @property
    def trigger_type(self) -> Any: ...


@runtime_checkable
class LifecycleConditionProtocol(Protocol):
    @property
    def condition_id(self) -> str: ...


@runtime_checkable
class LifecycleEventHandlerProtocol(Protocol):
    def handle(
        self,
        lifecycle: Any,
        event: LifecycleEvent,
        context: Any = None,
    ) -> Any: ...


@runtime_checkable
class LifecycleProcessorProtocol(Protocol):
    def process(
        self,
        lifecycle: Any,
        event: LifecycleEvent,
        context: Any = None,
    ) -> Any: ...


@runtime_checkable
class LifecycleProfileProtocol(Protocol):
    @property
    def profile_id(self) -> str: ...

    def is_event_permitted(self, event_type: Any) -> bool: ...


@runtime_checkable
class LifecycleProviderProtocol(Protocol):
    @property
    def provider_id(self) -> str: ...


@runtime_checkable
class LifecycleEventProviderProtocol(Protocol):
    @property
    def provider_id(self) -> str: ...

    def get_events(
        self,
        instrument_id: str,
        *,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]: ...


@runtime_checkable
class LifecycleHistoryProviderProtocol(Protocol):
    @property
    def provider_id(self) -> str: ...

    def get_historical_events(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]: ...


@runtime_checkable
class LifecycleValidatorProtocol(Protocol):
    def validate(
        self,
        target: Any,
        context: LifecycleContext | None = None,
    ) -> None: ...


@runtime_checkable
class LifecycleResolverProtocol(Protocol):
    def resolve(
        self,
        *,
        specification: Any = None,
        context: LifecycleContext | None = None,
    ) -> Any: ...


@runtime_checkable
class LifecycleSerialiserProtocol(Protocol):
    def to_dict(self, obj: Any) -> dict[str, Any]: ...

    def from_dict(self, data: Mapping[str, Any]) -> Any: ...


@runtime_checkable
class LifecycleSnapshotProtocol(Protocol):
    @property
    def snapshot_id(self) -> str: ...

    @property
    def instrument_id(self) -> Any: ...

    @property
    def fingerprint(self) -> str: ...


@runtime_checkable
class LifecycleProtocol(Protocol):
    @property
    def lifecycle_id(self) -> Any: ...

    @property
    def instrument_id(self) -> Any: ...

    def validate(self, context: LifecycleContext | None = None) -> None: ...

    def get_events(self, *, as_of: date | datetime | UTCTimestamp | None = None) -> tuple[LifecycleEvent, ...]: ...

    def get_dependencies(self) -> tuple[LifecycleDependency, ...]: ...

    def get_state(self) -> LifecycleState: ...

    def get_state_as_of(self, as_of: date | datetime | UTCTimestamp) -> LifecycleState: ...

    def is_active(self) -> bool: ...

    def is_complete(self) -> bool: ...

    def is_terminated(self) -> bool: ...

    def get_outstanding_obligations(self) -> tuple[Any, ...]: ...

    def fingerprint(self) -> str: ...


ALL_LIFECYCLE_PROTOCOLS: tuple[type, ...] = (
    LifecycleProtocol,
    LifecycleEventProtocol,
    LifecycleRuleProtocol,
    LifecycleScheduleProtocol,
    LifecycleScheduleGeneratorProtocol,
    LifecycleStateProtocol,
    LifecycleStateMachineProtocol,
    LifecycleTransitionProtocol,
    LifecycleTransitionGuardProtocol,
    LifecycleEventHandlerProtocol,
    LifecycleProcessorProtocol,
    LifecycleTriggerProtocol,
    LifecycleConditionProtocol,
    LifecycleProfileProtocol,
    LifecycleProviderProtocol,
    LifecycleEventProviderProtocol,
    LifecycleHistoryProviderProtocol,
    LifecycleValidatorProtocol,
    LifecycleResolverProtocol,
    LifecycleSerialiserProtocol,
    LifecycleSnapshotProtocol,
)
