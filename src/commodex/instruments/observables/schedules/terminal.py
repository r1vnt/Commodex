"""Terminal single-observation schedules (e.g. vanilla European option maturity) (Section 28.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from types import MappingProxyType
from typing import Any

from ...base.types import CalendarReference
from ...specifications.identifiers import _text
from ..enums import MissingObservationPolicy
from ..types import ObservationKey
from .base import BaseObservationSchedule
from .types import (
    MonitoringMode,
    ScheduleKind,
    ScheduledObservationItem,
    _coerce_calendar_ref,
    _coerce_missing_policy,
    _freeze_meta,
    _opt_text,
    _opt_utc,
    _req_date,
)

__all__ = (
    "TerminalObservationSchedule",
    "create_terminal_schedule",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class TerminalObservationSchedule(BaseObservationSchedule):
    """Immutable schedule requiring a single terminal observation on a date or exact instant."""

    schedule_id: str
    observable_reference: str
    observation_date: date | None = None
    observation_instant: datetime | None = None
    calendar_reference: CalendarReference | str | None = None
    expected_available_at: datetime | None = None
    unit: str | None = None
    currency: str | None = None
    missing_policy: MissingObservationPolicy | str | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "schedule_id", _text(self.schedule_id, "schedule_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        if (self.observation_date is None) == (self.observation_instant is None):
            raise ValueError("Specify exactly one of observation_date or observation_instant")
        if self.observation_date is not None:
            object.__setattr__(self, "observation_date", _req_date(self.observation_date, "observation_date"))
        if self.observation_instant is not None:
            object.__setattr__(self, "observation_instant", _opt_utc(self.observation_instant, "observation_instant"))
        object.__setattr__(self, "calendar_reference", _coerce_calendar_ref(self.calendar_reference))
        object.__setattr__(self, "expected_available_at", _opt_utc(self.expected_available_at, "expected_available_at"))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "missing_policy", _coerce_missing_policy(self.missing_policy))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def schedule_kind(self) -> ScheduleKind:
        return ScheduleKind.TERMINAL

    @property
    def monitoring_mode(self) -> MonitoringMode:
        return MonitoringMode.DISCRETE

    def to_scheduled_items(self) -> tuple[ScheduledObservationItem, ...]:
        key = (
            ObservationKey(observation_date=self.observation_date)
            if self.observation_date is not None
            else ObservationKey(instant=self.observation_instant)
        )
        return (
            ScheduledObservationItem(
                observable_reference=self.observable_reference,
                observation_key=key,
                expected_available_at=self.expected_available_at,
                unit=self.unit,
                currency=self.currency,
                missing_policy=self.missing_policy,
                label="terminal",
            ),
        )


def create_terminal_schedule(
    schedule_id: str,
    *,
    observable_reference: str,
    observation_date: date | None = None,
    observation_instant: datetime | None = None,
    **kwargs: Any,
) -> TerminalObservationSchedule:
    """Create an immutable :class:`TerminalObservationSchedule`."""
    return TerminalObservationSchedule(
        schedule_id=schedule_id,
        observable_reference=observable_reference,
        observation_date=observation_date,
        observation_instant=observation_instant,
        **kwargs,
    )
