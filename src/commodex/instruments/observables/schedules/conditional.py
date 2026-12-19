"""Conditional observation schedules activated following a contractual trigger (Section 28.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from .base import BaseObservationSchedule
from .types import (
    MonitoringMode,
    ScheduleKind,
    ScheduledObservationItem,
    _freeze_meta,
    _opt_utc,
    _req_utc,
)

__all__ = (
    "ConditionalObservationSchedule",
    "create_conditional_schedule",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ConditionalObservationSchedule(BaseObservationSchedule):
    """Immutable schedule wrapping an inner schedule that activates only upon a contractual trigger."""

    schedule_id: str
    trigger_condition_reference: str
    inner_schedule: BaseObservationSchedule
    is_activated: bool = False
    activated_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "schedule_id", _text(self.schedule_id, "schedule_id"))
        object.__setattr__(
            self,
            "trigger_condition_reference",
            _text(self.trigger_condition_reference, "trigger_condition_reference"),
        )
        if not isinstance(self.inner_schedule, BaseObservationSchedule):
            raise TypeError("inner_schedule must be a BaseObservationSchedule")
        if not isinstance(self.is_activated, bool):
            raise TypeError("is_activated must be a bool")
        act_at = _opt_utc(self.activated_at, "activated_at")
        if not self.is_activated and act_at is not None:
            raise ValueError("activated_at cannot be set when is_activated=False")
        object.__setattr__(self, "activated_at", act_at)
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def observable_reference(self) -> str:
        return self.inner_schedule.observable_reference

    @property
    def schedule_kind(self) -> ScheduleKind:
        return ScheduleKind.CONDITIONAL

    @property
    def monitoring_mode(self) -> MonitoringMode:
        if self.inner_schedule.requires_continuous_monitoring:
            return MonitoringMode.CONTINUOUS
        return MonitoringMode.CONDITIONAL

    def activate(self, *, activated_at: datetime) -> ConditionalObservationSchedule:
        """Return an activated immutable copy with explicit trigger timestamp."""
        return replace(self, is_activated=True, activated_at=_req_utc(activated_at, "activated_at"))

    def to_scheduled_items(self) -> tuple[ScheduledObservationItem, ...]:
        if not self.is_activated:
            return ()
        inner_items = self.inner_schedule.to_scheduled_items()
        return tuple(replace(item, is_conditional=True) for item in inner_items)


def create_conditional_schedule(
    schedule_id: str,
    *,
    trigger_condition_reference: str,
    inner_schedule: BaseObservationSchedule,
    **kwargs: Any,
) -> ConditionalObservationSchedule:
    """Create an immutable :class:`ConditionalObservationSchedule`."""
    return ConditionalObservationSchedule(
        schedule_id=schedule_id,
        trigger_condition_reference=trigger_condition_reference,
        inner_schedule=inner_schedule,
        **kwargs,
    )
