"""Holding period commencement (FIRST_HOLDING) and completion (LAST_HOLDING)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date

from ..enums import LifecycleEventStatus, LifecycleEventType, LifecycleWindowType
from ..events.factory import create_scheduled_event
from ..types import LifecycleEvent, LifecycleWindow
from .trading_status import TradingLifecycleRecord

__all__ = (
    "HoldingPeriod",
    "apply_holding_period",
)


@dataclass(frozen=True, slots=True)
class HoldingPeriod:
    """Applicable contractual holding period (distinct from trading and delivery dates)."""

    first_holding: date
    last_holding: date
    calendar_id: str | None = None

    def __post_init__(self) -> None:
        if type(self.first_holding) is not date or type(self.last_holding) is not date:
            raise TypeError("first_holding and last_holding must be exact civil dates")
        if self.last_holding < self.first_holding:
            raise ValueError("last_holding cannot precede first_holding")

    def contains(self, day: date) -> bool:
        if type(day) is not date:
            raise TypeError("day must be an exact civil date")
        return self.first_holding <= day <= self.last_holding

    def to_window(self, window_id: str = "WIN.HOLDING") -> LifecycleWindow:
        return LifecycleWindow(
            window_id=window_id,
            window_type=LifecycleWindowType.POSITION,
            start=self.first_holding,
            end=self.last_holding,
            calendar_id=self.calendar_id,
            description="Contractual holding period",
        )


def apply_holding_period(
    record: TradingLifecycleRecord,
    period: HoldingPeriod,
) -> tuple[TradingLifecycleRecord, tuple[LifecycleEvent, LifecycleEvent]]:
    """Attach FIRST_HOLDING and LAST_HOLDING dates to ``record`` and generate scheduled events."""
    if not isinstance(period, HoldingPeriod):
        raise TypeError("period must be a HoldingPeriod")
    updated = replace(record, holding_start=period.first_holding, holding_end=period.last_holding)
    e_first = create_scheduled_event(
        instrument_id=record.instrument_id,
        event_type=LifecycleEventType.FIRST_HOLDING,
        scheduled_at=period.first_holding,
        status=LifecycleEventStatus.SCHEDULED,
        calendar_id=period.calendar_id or record.calendar_id,
        specification_version=record.specification_version,
    ).to_lifecycle_event()
    e_last = create_scheduled_event(
        instrument_id=record.instrument_id,
        event_type=LifecycleEventType.LAST_HOLDING,
        scheduled_at=period.last_holding,
        status=LifecycleEventStatus.SCHEDULED,
        calendar_id=period.calendar_id or record.calendar_id,
        specification_version=record.specification_version,
        dependencies=(e_first.event_id,),
    ).to_lifecycle_event()
    return updated, (e_first, e_last)
