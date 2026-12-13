"""First trading date scheduling and occurrence confirmation."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime

from ....core.calendar.business_days import BusinessDayCalendar, adjust_business_day
from ....core.calendar.enums import BusinessDayConvention
from ....core.calendar.types import CalendarDefinition, UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event, create_scheduled_event
from ..types import TemporalPoint
from .listing import ListingActionResult
from .types import ListingRecord

__all__ = (
    "schedule_first_trade",
    "confirm_first_trade",
)


def schedule_first_trade(
    record: ListingRecord,
    *,
    first_trade_date: date,
    trading_calendar: CalendarDefinition | BusinessDayCalendar | None = None,
    business_day_convention: BusinessDayConvention = BusinessDayConvention.FOLLOWING,
) -> ListingActionResult:
    """Schedule the first date on which trading is permitted, delegating adjustment to Core Calendar."""
    if not isinstance(record, ListingRecord):
        raise TypeError("record must be a ListingRecord")
    if type(first_trade_date) is not date:
        raise TypeError("first_trade_date must be an exact civil date")
    adjusted = (
        adjust_business_day(first_trade_date, business_day_convention, trading_calendar)
        if trading_calendar is not None
        else first_trade_date
    )
    eff_list = record.effective_listing_date
    if eff_list is not None and adjusted < eff_list:
        raise ValueError(
            f"first_trade_date ({adjusted}) cannot precede listing date ({eff_list})"
        )
    updated = replace(record, first_trade_date=adjusted)
    cal_id = getattr(trading_calendar, "calendar_id", None)
    event = create_scheduled_event(
        instrument_id=record.instrument_id,
        event_type=LifecycleEventType.FIRST_TRADE,
        scheduled_at=adjusted,
        status=LifecycleEventStatus.SCHEDULED if record.is_confirmed else LifecycleEventStatus.PROJECTED,
        calendar_id=cal_id,
        specification_version=record.specification_version,
        metadata=record.metadata,
        payload={"listing_id": str(record.listing_id)},
    ).to_lifecycle_event()
    return ListingActionResult(record=updated, event=event)


def confirm_first_trade(
    record: ListingRecord,
    *,
    occurred_at: TemporalPoint | datetime,
    source_id: str,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> ListingActionResult:
    """Record confirmed opening of first trading for a confirmed listing."""
    if not record.is_confirmed:
        raise ValueError(f"Cannot confirm first trade for unconfirmed listing {record.listing_id!r}")
    src = _text(source_id, "source_id")
    ftd = occurred_at if type(occurred_at) is date else (
        occurred_at.value.date() if isinstance(occurred_at, UTCTimestamp) else occurred_at.date()
    )
    updated = replace(record, first_trade_date=ftd)
    event = create_observed_event(
        instrument_id=record.instrument_id,
        event_type=LifecycleEventType.FIRST_TRADE,
        occurred_at=occurred_at,
        source_id=src,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=record.specification_version,
        metadata=record.metadata,
        payload={"listing_id": str(record.listing_id)},
    ).to_lifecycle_event()
    return ListingActionResult(record=updated, event=event)
