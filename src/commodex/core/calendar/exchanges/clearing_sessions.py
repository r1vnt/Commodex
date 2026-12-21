"""
Clearing sessions (or clearing windows) are scheduled periods during 
which financial institutions, exchanges, or clearinghouses reconcile trades, calculate 
net obligations, and update account positions between trade execution and final settlement.

Clearing is an independent operational activity, not an execution state."""

from ..exchange_calendars import get_clearing_windows
from .types import ActivityWindow

__all__ = ("ActivityWindow", "get_clearing_windows")
