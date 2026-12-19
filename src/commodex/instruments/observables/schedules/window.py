"""Window-based observation schedules (pricing windows, trading windows) (Section 28.1)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import TimeInterval
from ...base.types import CalendarReference
from ...specifications.identifiers import _text
from ..enums import MissingObservationPolicy
from ..types import ObservationKey, ObservationWindow
from .base import BaseObservationSchedule
from .types import (
    MonitoringMode,
    ScheduleKind,
    ScheduledObservationItem,
    _coerce_calendar_ref,
    _coerce_missing_policy,
    _coerce_window,
    _freeze_meta,
    _opt_text,
)

__all__ = (
    "WindowObservationSchedule",
    "create_window_schedule",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class WindowObservationSchedule(BaseObservationSchedule):
    """Immutable schedule requiring observations across one or more explicit time windows."""

    schedule_id: str
    observable_reference: str
    windows: tuple[ObservationWindow, ...]
    calendar_reference: CalendarReference | str | None = None
    unit: str | None = None
    currency: str | None = None
    missing_policy: MissingObservationPolicy | str | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "schedule_id", _text(self.schedule_id, "schedule_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        wins = tuple(_coerce_window(w) for w in self.windows)
        if not wins:
            raise ValueError("WindowObservationSchedule requires at least one ObservationWindow")
        for prev, curr in zip(wins, wins[1:]):
            if curr.start < prev.start:
                raise ValueError("windows must be chronological")
        object.__setattr__(self, "windows", wins)
        object.__setattr__(self, "calendar_reference", _coerce_calendar_ref(self.calendar_reference))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "missing_policy", _coerce_missing_policy(self.missing_policy))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def schedule_kind(self) -> ScheduleKind:
        return ScheduleKind.WINDOW

    @property
    def monitoring_mode(self) -> MonitoringMode:
        return MonitoringMode.INTERVAL

    def to_scheduled_items(self) -> tuple[ScheduledObservationItem, ...]:
        return tuple(
            ScheduledObservationItem(
                observable_reference=self.observable_reference,
                observation_key=ObservationKey(window=w),
                unit=self.unit,
                currency=self.currency,
                missing_policy=self.missing_policy,
                label="window",
            )
            for w in self.windows
        )


def create_window_schedule(
    schedule_id: str,
    *,
    observable_reference: str,
    windows: Sequence[ObservationWindow | TimeInterval],
    **kwargs: Any,
) -> WindowObservationSchedule:
    """Create an immutable :class:`WindowObservationSchedule`."""
    return WindowObservationSchedule(
        schedule_id=schedule_id,
        observable_reference=observable_reference,
        windows=tuple(windows),  # type: ignore[arg-type]
        **kwargs,
    )
