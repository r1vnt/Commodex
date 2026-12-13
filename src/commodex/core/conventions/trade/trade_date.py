"""Trade date, booking date, and trade attribution conventions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time

from ...calendar.types import UTCTimestamp
from .enums import TradeDateRollPolicy

__all__ = [
    "TradeAttribution",
    "TradeDateConvention",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _exact_date(value: object, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact date")
    return value


def _exact_time(value: object, name: str) -> time:
    if type(value) is not time:
        raise TypeError(f"{name} must be an exact datetime.time")
    if value.tzinfo is not None:
        raise ValueError(f"{name} must be a naive wall-clock time; supply timezone separately")
    return value


@dataclass(frozen=True, slots=True)
class TradeDateConvention:
    """Rules governing trade date attribution, booking date, and value-date lag."""

    roll_policy: TradeDateRollPolicy = TradeDateRollPolicy.VENUE_BUSINESS_DATE
    trading_calendar_id: str | None = None
    booking_calendar_id: str | None = None
    session_cutoff_time: time | None = None
    timezone: str | None = None
    allow_backdated_booking: bool = False
    require_execution_timestamp: bool = True
    value_date_lag_days: int | None = None
    value_date_is_business_days: bool = True
    notes: str = ""

    def __post_init__(self) -> None:
        policy = TradeDateRollPolicy(self.roll_policy)
        if self.session_cutoff_time is not None:
            _exact_time(self.session_cutoff_time, "session_cutoff_time")
        for flag_name in (
            "allow_backdated_booking",
            "require_execution_timestamp",
            "value_date_is_business_days",
        ):
            if type(getattr(self, flag_name)) is not bool:
                raise TypeError(f"{flag_name} must be bool")
        if self.value_date_lag_days is not None:
            if (
                isinstance(self.value_date_lag_days, bool)
                or not isinstance(self.value_date_lag_days, int)
            ):
                raise TypeError("value_date_lag_days must be an int")
            if self.value_date_lag_days < 0:
                raise ValueError("value_date_lag_days must be non-negative")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "roll_policy", policy)
        object.__setattr__(
            self, "trading_calendar_id", _opt_text(self.trading_calendar_id, "trading_calendar_id")
        )
        object.__setattr__(
            self, "booking_calendar_id", _opt_text(self.booking_calendar_id, "booking_calendar_id")
        )
        object.__setattr__(self, "timezone", _opt_text(self.timezone, "timezone"))

    def validate_attribution(self, attribution: TradeAttribution) -> tuple[str, ...]:
        """Validate a :class:`TradeAttribution` record against this convention."""
        if not isinstance(attribution, TradeAttribution):
            raise TypeError("attribution must be a TradeAttribution")
        issues: list[str] = []
        if not self.allow_backdated_booking and attribution.booking_date < attribution.trade_date:
            issues.append(
                f"booking_date ({attribution.booking_date}) precedes trade_date ({attribution.trade_date})"
            )
        if self.require_execution_timestamp and attribution.execution_timestamp is None:
            issues.append("execution_timestamp is required by TradeDateConvention")
        if (
            attribution.value_date is not None
            and attribution.value_date < attribution.trade_date
        ):
            issues.append(
                f"value_date ({attribution.value_date}) precedes trade_date ({attribution.trade_date})"
            )
        return tuple(issues)


@dataclass(frozen=True, slots=True)
class TradeAttribution:
    """Explicit trade date, booking date, and optional execution/value-date attribution."""

    trade_date: date
    booking_date: date
    execution_timestamp: datetime | UTCTimestamp | None = None
    value_date: date | None = None
    trading_session_id: str | None = None

    def __post_init__(self) -> None:
        _exact_date(self.trade_date, "trade_date")
        _exact_date(self.booking_date, "booking_date")
        if self.value_date is not None:
            _exact_date(self.value_date, "value_date")
        if self.execution_timestamp is not None:
            if isinstance(self.execution_timestamp, UTCTimestamp):
                pass
            elif type(self.execution_timestamp) is datetime:
                object.__setattr__(
                    self, "execution_timestamp", UTCTimestamp(self.execution_timestamp)
                )
            else:
                raise TypeError("execution_timestamp must be timezone-aware datetime or UTCTimestamp")
        object.__setattr__(
            self, "trading_session_id", _opt_text(self.trading_session_id, "trading_session_id")
        )
