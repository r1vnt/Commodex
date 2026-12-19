"""Market quote timestamp handling and deterministic staleness checks (Section 8.2)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from ....core.calendar.types import UTCTimestamp

__all__ = (
    "QuoteTimestamps",
    "quote_age",
    "is_stale_quote",
)


def _opt_utc(value: datetime | UTCTimestamp | None, name: str) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, UTCTimestamp):
        return value.value
    if isinstance(value, datetime):
        return UTCTimestamp(value).value
    raise TypeError(f"{name} must be a timezone-aware datetime, UTCTimestamp, or None")


@dataclass(frozen=True, slots=True, kw_only=True)
class QuoteTimestamps:
    """Applicable market, exchange, receipt, and publication timestamps for a market quote."""

    quote_time: datetime | None = None
    exchange_time: datetime | None = None
    received_at: datetime | None = None
    published_at: datetime | None = None
    observation_date: date | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "quote_time", _opt_utc(self.quote_time, "quote_time"))
        object.__setattr__(self, "exchange_time", _opt_utc(self.exchange_time, "exchange_time"))
        object.__setattr__(self, "received_at", _opt_utc(self.received_at, "received_at"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        if self.observation_date is not None and type(self.observation_date) is not date:
            raise TypeError("observation_date must be an exact civil date or None")

    @property
    def effective_quote_time(self) -> datetime | None:
        return self.quote_time or self.exchange_time or self.published_at


def quote_age(timestamps: QuoteTimestamps, *, as_of: datetime | UTCTimestamp) -> timedelta | None:
    """Return elapsed time between the quote's market timestamp and explicit ``as_of`` (never uses system clock)."""
    if not isinstance(timestamps, QuoteTimestamps):
        raise TypeError("timestamps must be a QuoteTimestamps instance")
    as_of_utc = _opt_utc(as_of, "as_of")
    assert as_of_utc is not None
    qtime = timestamps.effective_quote_time
    if qtime is None:
        return None
    return as_of_utc - qtime


def is_stale_quote(
    timestamps: QuoteTimestamps,
    *,
    as_of: datetime | UTCTimestamp,
    max_age: timedelta,
) -> bool | None:
    """Return ``True`` if quote exceeds ``max_age`` at ``as_of``, ``False`` if fresh, or ``None`` if timestamp absent."""
    if not isinstance(max_age, timedelta) or max_age < timedelta(0):
        raise ValueError("max_age must be a non-negative timedelta")
    age = quote_age(timestamps, as_of=as_of)
    if age is None:
        return None
    return age > max_age
