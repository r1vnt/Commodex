"""Clearing, variation and trade-date conventions of a futures product.

The trade-date convention decides which trading day an execution belongs to:
exchanges close the trading day at a stated local time, and executions after
it (the evening session) belong to the next trading day. Business days come
from the shared calendar engine.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ...core.calendar.business_days import add_business_days, is_business_day
from .enums import VariationFrequency
from .exceptions import FuturesValidationError
from .identifiers import ClearingHouseId
from .references import CalendarReference, ConventionReference

__all__ = ["FuturesConventions"]


@dataclass(frozen=True, slots=True, kw_only=True)
class FuturesConventions:
    """How a product clears, settles variation and assigns trade dates.

    ``trading_day_close`` (local time in ``timezone``) ends a trading day:
    an execution at or after it belongs to the next business day. Without it
    the trade date is the local calendar date of execution (rolled forward
    when that is not a business day).
    """

    clearing_house_id: ClearingHouseId | None = None
    variation_frequency: VariationFrequency = VariationFrequency.DAILY
    timezone: str | None = None
    trading_day_close: time | None = None
    settlement_calendar: CalendarReference | None = None
    references: tuple[ConventionReference, ...] = ()

    def __post_init__(self):
        if self.clearing_house_id is not None:
            object.__setattr__(self, "clearing_house_id", ClearingHouseId(self.clearing_house_id))
        object.__setattr__(self, "variation_frequency", VariationFrequency(self.variation_frequency))
        if self.timezone is not None:
            try:
                ZoneInfo(self.timezone)
            except (ZoneInfoNotFoundError, ValueError) as error:
                raise FuturesValidationError(f"Unknown time zone {self.timezone!r}") from error
        if self.trading_day_close is not None:
            if not isinstance(self.trading_day_close, time) or self.trading_day_close.tzinfo is not None:
                raise FuturesValidationError("trading_day_close is a local time without a time zone")
            if self.timezone is None:
                raise FuturesValidationError("A trading-day close needs the exchange time zone")
        if self.settlement_calendar is not None and not isinstance(self.settlement_calendar, CalendarReference):
            raise FuturesValidationError("settlement_calendar must be a CalendarReference")
        object.__setattr__(self, "references", tuple(self.references))
        if not all(isinstance(r, ConventionReference) for r in self.references):
            raise FuturesValidationError("Convention references must be ConventionReference records")

    def trade_date_for(self, executed_at: datetime, calendar=None) -> date:
        """The trading day an execution at ``executed_at`` belongs to (weekdays unless ``calendar`` is given)."""
        if not isinstance(executed_at, datetime) or executed_at.utcoffset() is None:
            raise FuturesValidationError("executed_at must be a timezone-aware datetime")
        local = executed_at.astimezone(ZoneInfo(self.timezone)) if self.timezone else executed_at
        day = local.date()
        if self.trading_day_close is not None and local.time() >= self.trading_day_close:
            return add_business_days(day, 1, calendar)
        if not is_business_day(day, calendar):
            return add_business_days(day, 1, calendar)
        return day
