"""Tri-state permissions never equate missing reference data with a prohibition."""

from ..exchange_calendars import (
    get_scheduled_permissions,
    is_scheduled_open,
    is_trading_scheduled,
)
from .registry import UnknownTradingPermissionError
from .types import TradingPermissions

__all__ = (
    "TradingPermissions",
    "UnknownTradingPermissionError",
    "get_scheduled_permissions",
    "is_scheduled_open",
    "is_trading_scheduled",
)
