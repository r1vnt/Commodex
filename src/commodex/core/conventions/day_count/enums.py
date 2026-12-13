"""Physical and calendar measures available through exposure()."""

from enum import StrEnum


class CountBasis(StrEnum):
    CALENDAR_DAYS = "CALENDAR_DAYS"
    BUSINESS_DAYS = "BUSINESS_DAYS"
    TRADING_DAYS = "TRADING_DAYS"
    TRADING_HOURS = "TRADING_HOURS"
    ELAPSED_HOURS = "ELAPSED_HOURS"
    DELIVERY_DAYS = "DELIVERY_DAYS"
    DELIVERY_HOURS = "DELIVERY_HOURS"
    POWER_HOURS = "POWER_HOURS"
    GAS_FLOW_DAYS = "GAS_FLOW_DAYS"
