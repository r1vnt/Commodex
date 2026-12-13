"""Instrument-level restrictions independent of session availability."""

from enum import StrEnum


class TradingStatus(StrEnum):
    ACTIVE = "active"
    SUSPENDED = "suspended"
    CLOSE_ONLY = "close_only"
    DELISTED = "delisted"

    def permits_trading(self, *, closing_only=False) -> bool:
        if type(closing_only) is not bool:
            raise TypeError("closing_only must be boolean")
        return self is TradingStatus.ACTIVE or (self is TradingStatus.CLOSE_ONLY and closing_only)
