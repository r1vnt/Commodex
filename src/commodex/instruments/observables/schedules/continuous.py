"""Continuously monitored observation schedules (e.g. continuous barriers) (Section 28.1).

Strictly retains the requirement for continuous monitoring and refuses silent
equivalence or lossy flattening into a discrete daily sampling schedule.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import TimeInterval
from ...base.types import CalendarReference
from ...specifications.identifiers import _text
from ..types import ObservationWindow
from .base import BaseObservationSchedule
from .types import (
    MonitoringMode,
    ScheduleKind,
    ScheduledObservationItem,
    _coerce_calendar_ref,
    _coerce_window,
    _freeze_meta,
    _opt_text,
    _req_utc,
)

__all__ = (
    "ContinuousObservationSchedule",
    "create_continuous_schedule",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ContinuousObservationSchedule(BaseObservationSchedule):
    """Immutable schedule declaring contractual continuous monitoring over a defined span.

    Cannot be silently converted into a discrete daily sampling schedule.
    """

    schedule_id: str
    observable_reference: str
    monitoring_window: ObservationWindow
    venue_or_source_basis: str
    excluded_windows: tuple[ObservationWindow, ...] = ()
    calendar_reference: CalendarReference | str | None = None
    unit: str | None = None
    currency: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "schedule_id", _text(self.schedule_id, "schedule_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        object.__setattr__(self, "monitoring_window", _coerce_window(self.monitoring_window))
        object.__setattr__(self, "venue_or_source_basis", _text(self.venue_or_source_basis, "venue_or_source_basis"))
        object.__setattr__(self, "excluded_windows", tuple(_coerce_window(w) for w in self.excluded_windows))
        object.__setattr__(self, "calendar_reference", _coerce_calendar_ref(self.calendar_reference))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def schedule_kind(self) -> ScheduleKind:
        return ScheduleKind.CONTINUOUS

    @property
    def monitoring_mode(self) -> MonitoringMode:
        return MonitoringMode.CONTINUOUS

    def is_monitored_at(self, instant: datetime) -> bool:
        """Return True if aware UTC ``instant`` lies inside ``monitoring_window`` and outside ``excluded_windows``."""
        ts = _req_utc(instant, "instant")
        if ts < self.monitoring_window.start or ts > self.monitoring_window.end:
            return False
        for exc in self.excluded_windows:
            if exc.start <= ts <= exc.end:
                return False
        return True

    def to_scheduled_items(self) -> tuple[ScheduledObservationItem, ...]:
        raise ValueError(
            f"ContinuousObservationSchedule {self.schedule_id!r} requires continuous monitoring and "
            "cannot be silently equated with or flattened into a discrete sampling schedule"
        )


def create_continuous_schedule(
    schedule_id: str,
    *,
    observable_reference: str,
    monitoring_window: ObservationWindow | TimeInterval,
    venue_or_source_basis: str,
    excluded_windows: Sequence[ObservationWindow | TimeInterval] = (),
    **kwargs: Any,
) -> ContinuousObservationSchedule:
    """Create an immutable :class:`ContinuousObservationSchedule`."""
    return ContinuousObservationSchedule(
        schedule_id=schedule_id,
        observable_reference=observable_reference,
        monitoring_window=monitoring_window,  # type: ignore[arg-type]
        venue_or_source_basis=venue_or_source_basis,
        excluded_windows=tuple(excluded_windows),  # type: ignore[arg-type]
        **kwargs,
    )
