"""Event-driven observation schedules (assay receipt, B/L issuance, registry confirmation) (Section 28.1)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import MissingObservationPolicy
from ..types import ObservationKey
from .base import BaseObservationSchedule
from .types import (
    MonitoringMode,
    ScheduleKind,
    ScheduledObservationItem,
    _coerce_missing_policy,
    _freeze_meta,
    _opt_text,
    _req_utc,
)

__all__ = (
    "EventDrivenObservationSchedule",
    "create_event_driven_schedule",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class EventDrivenObservationSchedule(BaseObservationSchedule):
    """Immutable schedule declaring observations triggered by external domain events rather than calendar dates."""

    schedule_id: str
    observable_reference: str
    trigger_event_kinds: tuple[str, ...]
    expected_lag_hours: int | None = None
    observed_trigger_timestamps: tuple[datetime, ...] = ()
    unit: str | None = None
    currency: str | None = None
    missing_policy: MissingObservationPolicy | str | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "schedule_id", _text(self.schedule_id, "schedule_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        kinds = tuple(_text(k, "trigger_event_kind") for k in self.trigger_event_kinds)
        if not kinds:
            raise ValueError("trigger_event_kinds cannot be empty")
        object.__setattr__(self, "trigger_event_kinds", kinds)
        if self.expected_lag_hours is not None:
            if isinstance(self.expected_lag_hours, bool) or not isinstance(self.expected_lag_hours, int) or self.expected_lag_hours < 0:
                raise ValueError("expected_lag_hours must be a non-negative integer")
        ts = tuple(_req_utc(t, "observed_trigger_timestamp") for t in self.observed_trigger_timestamps)
        for prev, curr in zip(ts, ts[1:]):
            if curr <= prev:
                raise ValueError("observed_trigger_timestamps must be strictly chronological")
        object.__setattr__(self, "observed_trigger_timestamps", ts)
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "missing_policy", _coerce_missing_policy(self.missing_policy))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def schedule_kind(self) -> ScheduleKind:
        return ScheduleKind.EVENT_DRIVEN

    @property
    def monitoring_mode(self) -> MonitoringMode:
        return MonitoringMode.EVENT_DRIVEN

    def to_scheduled_items(self) -> tuple[ScheduledObservationItem, ...]:
        lag = timedelta(hours=self.expected_lag_hours) if self.expected_lag_hours is not None else None
        return tuple(
            ScheduledObservationItem(
                observable_reference=self.observable_reference,
                observation_key=ObservationKey(instant=t),
                expected_available_at=(t + lag) if lag is not None else None,
                unit=self.unit,
                currency=self.currency,
                missing_policy=self.missing_policy,
                label="event_driven",
            )
            for t in self.observed_trigger_timestamps
        )


def create_event_driven_schedule(
    schedule_id: str,
    *,
    observable_reference: str,
    trigger_event_kinds: Sequence[str],
    **kwargs: Any,
) -> EventDrivenObservationSchedule:
    """Create an immutable :class:`EventDrivenObservationSchedule`."""
    return EventDrivenObservationSchedule(
        schedule_id=schedule_id,
        observable_reference=observable_reference,
        trigger_event_kinds=tuple(trigger_event_kinds),
        **kwargs,
    )
