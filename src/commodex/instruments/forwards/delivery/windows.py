"""Permitted delivery windows: delivery months, loading, arrival and laycan windows.

A window is a half-open UTC interval ``[start, end)`` with a kind. Narrower
windows (a laycan inside a loading window, a nominated slot inside a
delivery month) are checked to fit inside the window they narrow, so a
nomination can never move delivery outside the contract.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum
from zoneinfo import ZoneInfo

from ...lifecycle.delivery import DeliveryWindowSpec
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError

__all__ = [
    "DeliveryWindow",
    "WindowKind",
    "delivery_month",
]


class WindowKind(StrEnum):
    DELIVERY = "delivery"
    DELIVERY_MONTH = "delivery_month"
    LOADING = "loading"
    ARRIVAL = "arrival"
    LAYCAN = "laycan"
    TRANSFER = "transfer"
    NOMINATED = "nominated"


def _aware(value, name):
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ForwardValidationError(f"{name} must be a timezone-aware datetime")
    return value


@dataclass(frozen=True, slots=True)
class DeliveryWindow:
    window_id: str
    start: datetime
    end: datetime
    kind: WindowKind = WindowKind.DELIVERY
    label: str = ""

    def __post_init__(self):
        object.__setattr__(self, "window_id", _text(self.window_id, "window_id"))
        _aware(self.start, "start")
        _aware(self.end, "end")
        if self.end <= self.start:
            raise ForwardValidationError(f"Window {self.window_id} must end after it starts")
        object.__setattr__(self, "kind", WindowKind(self.kind))

    @property
    def duration(self) -> timedelta:
        return self.end - self.start

    def contains(self, at: datetime) -> bool:
        return self.start <= _aware(at, "at") < self.end

    def covers(self, other: DeliveryWindow) -> bool:
        return self.start <= other.start and other.end <= self.end

    def overlaps(self, other: DeliveryWindow) -> bool:
        return self.start < other.end and other.start < self.end

    def has_ended(self, as_of: datetime) -> bool:
        return _aware(as_of, "as_of") >= self.end

    def narrowed(self, window_id: str, start: datetime, end: datetime, *, kind: WindowKind | str = WindowKind.NOMINATED,
                 label: str = "") -> DeliveryWindow:
        """A narrower window inside this one, e.g. a laycan inside the loading window."""
        child = DeliveryWindow(window_id, start, end, kind, label)
        if not self.covers(child):
            raise ForwardValidationError(f"Window {window_id} must lie inside {self.window_id}")
        return child

    def to_lifecycle(self, *, instrument_id: str, delivery_location: str | None = None,
                     calendar_id: str | None = None, timezone: str | None = None) -> DeliveryWindowSpec:
        """The equivalent shared lifecycle window specification."""
        return DeliveryWindowSpec(window_id=self.window_id, instrument_id=instrument_id, start_at=self.start,
                                  end_at=self.end, delivery_location=delivery_location, calendar_id=calendar_id,
                                  timezone=timezone)


def delivery_month(year: int, month: int, *, timezone: str = "UTC", window_id: str | None = None) -> DeliveryWindow:
    """The agreed delivery month as a window from local midnight on the 1st to the next month."""
    if not 1 <= month <= 12:
        raise ForwardValidationError(f"Invalid month {month}")
    zone = ZoneInfo(timezone)
    first = date(year, month, 1)
    following = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    return DeliveryWindow(window_id or f"{year:04d}-{month:02d}",
                          datetime.combine(first, datetime.min.time(), zone),
                          datetime.combine(following, datetime.min.time(), zone),
                          WindowKind.DELIVERY_MONTH, f"{year:04d}-{month:02d}")
