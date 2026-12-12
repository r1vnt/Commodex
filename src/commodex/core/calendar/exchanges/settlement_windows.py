"""Settlement observation windows may overlap permitted execution."""

from ..exchange_calendars import get_settlement_windows
from .types import ActivityWindow

__all__ = ("ActivityWindow", "get_settlement_windows")
