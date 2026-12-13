"""Position-processing dates (FIRST_POSITION and LAST_POSITION)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date

from ..enums import LifecycleEventStatus, LifecycleEventType, LifecycleWindowType
from ..events.factory import create_scheduled_event
from ..types import LifecycleEvent, LifecycleWindow
from .trading_status import TradingLifecycleRecord

__all__ = (
    "PositionDateWindow",
    "apply_position_dates",
)


@dataclass(frozen=True, slots=True)
class PositionDateWindow:
    """Applicable contractual position-processing period (FIRST_POSITION .. LAST_POSITION)."""

    first_position: date
    last_position: date
    calendar_id: str | None = None

    def __post_init__(self) -> None:
        if type(self.first_position) is not date or type(self.last_position) is not date:
            raise TypeError("first_position and last_position must be exact civil dates")
        if self.last_position < self.first_position:
            raise ValueError("last_position cannot precede first_position")

    def contains(self, day: date) -> bool:
        if type(day) is not date:
            raise TypeError("day must be an exact civil date")
        return self.first_position <= day <= self.last_position

    def to_window(self, window_id: str = "WIN.POSITION") -> LifecycleWindow:
        return LifecycleWindow(
            window_id=window_id,
            window_type=LifecycleWindowType.POSITION,
            start=self.first_position,
            end=self.last_position,
            calendar_id=self.calendar_id,
            description="Contractual position-processing window",
        )


def apply_position_dates(
    record: TradingLifecycleRecord,
    window: PositionDateWindow,
) -> tuple[TradingLifecycleRecord, tuple[LifecycleEvent, LifecycleEvent]]:
    """Attach FIRST_POSITION and LAST_POSITION dates to ``record`` and emit scheduled events."""
    if not isinstance(window, PositionDateWindow):
        raise TypeError("window must be a PositionDateWindow")
    updated = replace(record, position_start=window.first_position, position_end=window.last_position)
    e_first = create_scheduled_event(
        instrument_id=record.instrument_id,
        event_type=LifecycleEventType.FIRST_POSITION,
        scheduled_at=window.first_position,
        status=LifecycleEventStatus.SCHEDULED,
        calendar_id=window.calendar_id or record.calendar_id,
        specification_version=record.specification_version,
    ).to_lifecycle_event()
    e_last = create_scheduled_event(
        instrument_id=record.instrument_id,
        event_type=LifecycleEventType.LAST_POSITION,
        scheduled_at=window.last_position,
        status=LifecycleEventStatus.SCHEDULED,
        calendar_id=window.calendar_id or record.calendar_id,
        specification_version=record.specification_version,
        dependencies=(e_first.event_id,),
    ).to_lifecycle_event()
    return updated, (e_first, e_last)
