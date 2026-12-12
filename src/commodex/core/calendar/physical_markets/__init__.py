"""Physical calendars use explicit market IDs and never require a futures symbol."""

from ..market_calendars import (
    get_auction_calendar,
    get_physical_market_calendar,
    get_procurement_calendar,
    get_tender_calendar,
)
from .base import (
    PhysicalDeliveryWindow,
    PhysicalEvent,
    PhysicalMarketCalendar,
    PhysicalMarketConvention,
    PhysicalMarketRegistry,
    PhysicalSchedule,
    market_rule_id,
)

__all__ = (
    "get_auction_calendar",
    "get_physical_market_calendar",
    "get_procurement_calendar",
    "get_tender_calendar",
)


__all__ += (
    "PhysicalDeliveryWindow",
    "PhysicalEvent",
    "PhysicalMarketCalendar",
    "PhysicalMarketConvention",
    "PhysicalMarketRegistry",
    "PhysicalSchedule",
    "market_rule_id",
)
