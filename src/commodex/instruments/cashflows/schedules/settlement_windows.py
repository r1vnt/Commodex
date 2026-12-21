"""Contractual settlement windows specifying earliest, latest, and agreed payment deadlines."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from ....core.calendar import business_days as bd
from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from .payment_lags import PaymentLag, apply_payment_lag

__all__ = (
    "SettlementWindow",
    "build_settlement_window",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementWindow:
    """Contractual payment window bounding earliest, agreed, and latest permissible settlement dates."""

    earliest_date: date
    latest_date: date
    agreed_date: date | None = None
    cutoff_time_utc: datetime | None = None
    window_label: str | None = None

    def __post_init__(self) -> None:
        if type(self.earliest_date) is not date or type(self.latest_date) is not date:
            raise TypeError("earliest_date and latest_date must be datetime.date instances")
        if self.latest_date < self.earliest_date:
            raise ValueError(f"latest_date ({self.latest_date}) precedes earliest_date ({self.earliest_date})")
        if self.agreed_date is not None:
            if type(self.agreed_date) is not date:
                raise TypeError("agreed_date must be a datetime.date or None")
            if not (self.earliest_date <= self.agreed_date <= self.latest_date):
                raise ValueError(
                    f"agreed_date ({self.agreed_date}) must lie within [{self.earliest_date}, {self.latest_date}]"
                )
        if self.cutoff_time_utc is not None:
            if isinstance(self.cutoff_time_utc, UTCTimestamp):
                object.__setattr__(self, "cutoff_time_utc", self.cutoff_time_utc.value)
            elif isinstance(self.cutoff_time_utc, datetime):
                object.__setattr__(self, "cutoff_time_utc", UTCTimestamp(self.cutoff_time_utc).value)
            else:
                raise TypeError("cutoff_time_utc must be a timezone-aware datetime or UTCTimestamp")
        if self.window_label is not None:
            object.__setattr__(self, "window_label", _text(self.window_label, "window_label"))

    @property
    def effective_deadline(self) -> date:
        """Return ``agreed_date`` if agreed, otherwise ``latest_date``."""
        return self.agreed_date or self.latest_date

    def contains(self, day: date) -> bool:
        if type(day) is not date:
            raise TypeError("day must be a datetime.date")
        return self.earliest_date <= day <= self.latest_date

    def is_before_window(self, day: date) -> bool:
        if type(day) is not date:
            raise TypeError("day must be a datetime.date")
        return day < self.earliest_date

    def is_past_deadline(self, evaluation_at: date | datetime) -> bool:
        if isinstance(evaluation_at, datetime):
            utc_dt = UTCTimestamp(evaluation_at).value
            if self.cutoff_time_utc is not None:
                return utc_dt > self.cutoff_time_utc
            return utc_dt.date() > self.effective_deadline
        if type(evaluation_at) is date:
            return evaluation_at > self.effective_deadline
        raise TypeError("evaluation_at must be a datetime.date or timezone-aware datetime")


def build_settlement_window(
    anchor_date: date,
    *,
    earliest_lag: PaymentLag,
    latest_lag: PaymentLag,
    agreed_lag: PaymentLag | None = None,
    calendar: bd.BusinessDayCalendar | None = None,
    trading_calendar: Any = None,
    window_label: str | None = None,
) -> SettlementWindow:
    """Derive a :class:`SettlementWindow` relative to ``anchor_date`` using Core Calendar lags."""
    _, earliest = apply_payment_lag(anchor_date, earliest_lag, calendar=calendar, trading_calendar=trading_calendar)
    _, latest = apply_payment_lag(anchor_date, latest_lag, calendar=calendar, trading_calendar=trading_calendar)
    agreed: date | None = None
    if agreed_lag is not None:
        _, agreed = apply_payment_lag(anchor_date, agreed_lag, calendar=calendar, trading_calendar=trading_calendar)
    return SettlementWindow(
        earliest_date=earliest,
        latest_date=latest,
        agreed_date=agreed,
        window_label=window_label,
    )
