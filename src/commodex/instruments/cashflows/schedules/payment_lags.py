"""Payment lag definitions and offset calculation delegating to ``commodex.core.calendar``."""

from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Any

from ....core.calendar import business_days as bd
from ....core.calendar import calendar_days as cd
from ....core.calendar import trading_days as td
from ....core.calendar.enums import BusinessDayConvention, EndOfMonthPolicy

__all__ = (
    "PaymentLagBasis",
    "PaymentLag",
    "apply_payment_lag",
)


class PaymentLagBasis(StrEnum):
    """Counting and roll basis for payment-date offsets."""

    SAME_DAY = "same_day"
    CALENDAR_DAYS = "calendar_days"
    BUSINESS_DAYS = "business_days"
    TRADING_DAYS = "trading_days"
    MONTHS = "months"
    DAY_OF_FOLLOWING_MONTH = "day_of_following_month"
    BUSINESS_DAY_OF_FOLLOWING_MONTH = "business_day_of_following_month"
    END_OF_MONTH = "end_of_month"
    BUSINESS_END_OF_MONTH = "business_end_of_month"


@dataclass(frozen=True, slots=True, kw_only=True)
class PaymentLag:
    """Configurable payment offset supporting calendar, business, trading, following-month, and EOM rules."""

    offset: int = 0
    basis: PaymentLagBasis = PaymentLagBasis.BUSINESS_DAYS
    day_of_month: int | None = None
    months_ahead: int = 1
    business_day_convention: BusinessDayConvention = BusinessDayConvention.FOLLOWING
    end_of_month_policy: EndOfMonthPolicy = EndOfMonthPolicy.CLAMP

    def __post_init__(self) -> None:
        if isinstance(self.offset, bool) or not isinstance(self.offset, int):
            raise TypeError(f"PaymentLag.offset must be an int (got {self.offset!r})")
        b = self.basis if isinstance(self.basis, PaymentLagBasis) else PaymentLagBasis(str(self.basis))
        bdc = (
            self.business_day_convention
            if isinstance(self.business_day_convention, BusinessDayConvention)
            else BusinessDayConvention.from_wire(str(self.business_day_convention))
        )
        eom = (
            self.end_of_month_policy
            if isinstance(self.end_of_month_policy, EndOfMonthPolicy)
            else EndOfMonthPolicy.from_wire(str(self.end_of_month_policy))
        )
        if isinstance(self.months_ahead, bool) or not isinstance(self.months_ahead, int) or self.months_ahead < 0:
            raise ValueError(f"months_ahead must be an int >= 0 (got {self.months_ahead!r})")

        if b in (PaymentLagBasis.DAY_OF_FOLLOWING_MONTH, PaymentLagBasis.BUSINESS_DAY_OF_FOLLOWING_MONTH):
            dom = self.day_of_month if self.day_of_month is not None else self.offset
            if isinstance(dom, bool) or not isinstance(dom, int) or not (1 <= dom <= 31):
                raise ValueError(f"{b.value} requires day_of_month (or offset) in 1..31 (got {dom!r})")
            object.__setattr__(self, "day_of_month", dom)
        elif self.day_of_month is not None:
            if isinstance(self.day_of_month, bool) or not isinstance(self.day_of_month, int) or not (1 <= self.day_of_month <= 31):
                raise ValueError(f"day_of_month must be in 1..31 (got {self.day_of_month!r})")

        object.__setattr__(self, "basis", b)
        object.__setattr__(self, "business_day_convention", bdc)
        object.__setattr__(self, "end_of_month_policy", eom)

    @classmethod
    def same_day(cls, *, business_day_convention: BusinessDayConvention = BusinessDayConvention.UNADJUSTED) -> PaymentLag:
        return cls(offset=0, basis=PaymentLagBasis.SAME_DAY, business_day_convention=business_day_convention)

    @classmethod
    def calendar_days(
        cls,
        days: int,
        *,
        business_day_convention: BusinessDayConvention = BusinessDayConvention.FOLLOWING,
    ) -> PaymentLag:
        return cls(offset=days, basis=PaymentLagBasis.CALENDAR_DAYS, business_day_convention=business_day_convention)

    @classmethod
    def business_days(
        cls,
        days: int,
        *,
        business_day_convention: BusinessDayConvention = BusinessDayConvention.FOLLOWING,
    ) -> PaymentLag:
        return cls(offset=days, basis=PaymentLagBasis.BUSINESS_DAYS, business_day_convention=business_day_convention)

    @classmethod
    def trading_days(
        cls,
        days: int,
        *,
        business_day_convention: BusinessDayConvention = BusinessDayConvention.FOLLOWING,
    ) -> PaymentLag:
        return cls(offset=days, basis=PaymentLagBasis.TRADING_DAYS, business_day_convention=business_day_convention)

    @classmethod
    def day_of_following_month(
        cls,
        day: int,
        *,
        months_ahead: int = 1,
        business_day_convention: BusinessDayConvention = BusinessDayConvention.FOLLOWING,
    ) -> PaymentLag:
        return cls(
            offset=day,
            day_of_month=day,
            months_ahead=months_ahead,
            basis=PaymentLagBasis.DAY_OF_FOLLOWING_MONTH,
            business_day_convention=business_day_convention,
        )

    @classmethod
    def business_day_of_following_month(
        cls,
        nth_business_day: int,
        *,
        months_ahead: int = 1,
    ) -> PaymentLag:
        return cls(
            offset=nth_business_day,
            day_of_month=nth_business_day,
            months_ahead=months_ahead,
            basis=PaymentLagBasis.BUSINESS_DAY_OF_FOLLOWING_MONTH,
            business_day_convention=BusinessDayConvention.UNADJUSTED,
        )

    @classmethod
    def end_of_month(
        cls,
        *,
        months_ahead: int = 0,
        business_day_convention: BusinessDayConvention = BusinessDayConvention.PRECEDING,
    ) -> PaymentLag:
        return cls(
            offset=0,
            months_ahead=months_ahead,
            basis=PaymentLagBasis.END_OF_MONTH,
            business_day_convention=business_day_convention,
        )


def _add_trading_days_dispatch(anchor: date, offset: int, trading_calendar: Any, business_calendar: Any) -> date:
    if offset == 0:
        return anchor
    if trading_calendar is not None:
        try:
            return td.add_trading_days(anchor, offset, calendar=trading_calendar)
        except TypeError:
            # Allow BusinessDayCalendar passed directly as a lightweight trading calendar
            if isinstance(trading_calendar, bd.BusinessDayCalendar):
                return bd.add_business_days(anchor, offset, calendar=trading_calendar)
            raise
    return bd.add_business_days(anchor, offset, calendar=business_calendar)


def apply_payment_lag(
    anchor_date: date,
    lag: PaymentLag,
    *,
    calendar: bd.BusinessDayCalendar | None = None,
    trading_calendar: Any = None,
) -> tuple[date, date]:
    """Apply ``lag`` to ``anchor_date`` via ``core.calendar`` and return ``(unadjusted_date, adjusted_date)``."""
    if type(anchor_date) is not date:
        raise TypeError(f"anchor_date must be a datetime.date (got {type(anchor_date).__name__})")
    if not isinstance(lag, PaymentLag):
        raise TypeError(f"lag must be a PaymentLag (got {type(lag).__name__})")

    b = lag.basis
    if b is PaymentLagBasis.SAME_DAY:
        unadjusted = anchor_date
        adjusted = bd.adjust_business_day(unadjusted, lag.business_day_convention, calendar=calendar)
        return (unadjusted, adjusted)

    if b is PaymentLagBasis.CALENDAR_DAYS:
        unadjusted = cd.add_days(anchor_date, lag.offset)
        adjusted = bd.adjust_business_day(unadjusted, lag.business_day_convention, calendar=calendar)
        return (unadjusted, adjusted)

    if b is PaymentLagBasis.BUSINESS_DAYS:
        shifted = bd.add_business_days(anchor_date, lag.offset, calendar=calendar)
        adjusted = bd.adjust_business_day(shifted, lag.business_day_convention, calendar=calendar) if lag.offset == 0 else shifted
        return (shifted, adjusted)

    if b is PaymentLagBasis.TRADING_DAYS:
        shifted = _add_trading_days_dispatch(anchor_date, lag.offset, trading_calendar, calendar)
        adjusted = bd.adjust_business_day(shifted, lag.business_day_convention, calendar=calendar)
        return (shifted, adjusted)

    if b is PaymentLagBasis.MONTHS:
        unadjusted = cd.add_months(anchor_date, lag.offset, end_of_month=lag.end_of_month_policy)
        adjusted = bd.adjust_business_day(unadjusted, lag.business_day_convention, calendar=calendar)
        return (unadjusted, adjusted)

    if b is PaymentLagBasis.DAY_OF_FOLLOWING_MONTH:
        assert lag.day_of_month is not None
        target_month_ref = cd.add_months(date(anchor_date.year, anchor_date.month, 1), lag.months_ahead)
        last_day = monthrange(target_month_ref.year, target_month_ref.month)[1]
        clamped_day = min(lag.day_of_month, last_day)
        unadjusted = date(target_month_ref.year, target_month_ref.month, clamped_day)
        adjusted = bd.adjust_business_day(unadjusted, lag.business_day_convention, calendar=calendar)
        return (unadjusted, adjusted)

    if b is PaymentLagBasis.BUSINESS_DAY_OF_FOLLOWING_MONTH:
        assert lag.day_of_month is not None
        target_month_ref = cd.add_months(date(anchor_date.year, anchor_date.month, 1), lag.months_ahead)
        target_bd = bd.nth_business_day_of_month(
            target_month_ref.year, target_month_ref.month, lag.day_of_month, calendar=calendar
        )
        return (target_bd, target_bd)

    if b is PaymentLagBasis.END_OF_MONTH:
        target_month_ref = cd.add_months(date(anchor_date.year, anchor_date.month, 1), lag.months_ahead)
        unadjusted = cd.end_of_month(target_month_ref)
        adjusted = bd.adjust_business_day(unadjusted, lag.business_day_convention, calendar=calendar)
        return (unadjusted, adjusted)

    if b is PaymentLagBasis.BUSINESS_END_OF_MONTH:
        target_month_ref = cd.add_months(date(anchor_date.year, anchor_date.month, 1), lag.months_ahead)
        last_bd = bd.last_business_day_of_month(target_month_ref.year, target_month_ref.month, calendar=calendar)
        return (last_bd, last_bd)

    raise ValueError(f"Unsupported PaymentLagBasis: {b!r}")
