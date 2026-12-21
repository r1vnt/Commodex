"""Interest, fee, and coupon accrual period generation backed by Core Calendar and Day-Count conventions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from ....core.calendar import business_days as bd
from ....core.calendar.enums import BusinessDayConvention
from ....core.conventions import day_count as dc
from .base import PaymentConventionKind
from .frequencies import FrequencySpec, ScheduleFrequency
from .payment_dates import adjust_payment_date
from .payment_lags import PaymentLag, apply_payment_lag
from .stubs import StubRule, generate_stub_aware_periods

__all__ = (
    "AccrualPeriodEntry",
    "generate_accrual_periods",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class AccrualPeriodEntry:
    """Single interest, fee, or coupon accrual interval with Core day-count year fraction."""

    period_index: int
    unadjusted_start: date
    unadjusted_end: date
    accrual_start: date
    accrual_end: date
    unadjusted_payment_date: date
    payment_date: date
    day_count_convention: str
    year_fraction: Decimal
    calendar_days: int
    is_stub: bool = False
    stub_position: str | None = None


def generate_accrual_periods(
    start_date: date,
    end_date: date,
    *,
    frequency: FrequencySpec | ScheduleFrequency,
    day_count_convention: dc.DayCountConvention | str = "ACT/360",
    stub_rule: StubRule = StubRule.SHORT_FRONT,
    accrual_adjustment: BusinessDayConvention = BusinessDayConvention.MODIFIED_FOLLOWING,
    payment_convention: PaymentConventionKind = PaymentConventionKind.IN_ARREARS,
    payment_lag: PaymentLag | None = None,
    calendar: bd.BusinessDayCalendar | None = None,
    trading_calendar: Any = None,
) -> tuple[AccrualPeriodEntry, ...]:
    """Generate adjusted accrual intervals and Core day-count fractions for interest, fees, or coupons."""
    pconv = (
        payment_convention
        if isinstance(payment_convention, PaymentConventionKind)
        else PaymentConventionKind(str(payment_convention))
    )
    lag = payment_lag if payment_lag is not None else PaymentLag.same_day(business_day_convention=accrual_adjustment)
    boundaries = generate_stub_aware_periods(start_date, end_date, frequency, stub_rule=stub_rule)
    dc_label = str(day_count_convention)

    entries: list[AccrualPeriodEntry] = []
    for idx, bound in enumerate(boundaries):
        adj_start = adjust_payment_date(bound.start_date, convention=accrual_adjustment, calendar=calendar)
        adj_end = adjust_payment_date(bound.end_date, convention=accrual_adjustment, calendar=calendar)
        if adj_end < adj_start:
            raise ValueError(
                f"Adjusted accrual_end ({adj_end}) precedes adjusted accrual_start ({adj_start}) in period {idx}"
            )

        yf = dc.year_fraction(adj_start, adj_end, day_count_convention)
        anchor = adj_start if pconv is PaymentConventionKind.IN_ADVANCE else adj_end
        unadj_pay, adj_pay = apply_payment_lag(anchor, lag, calendar=calendar, trading_calendar=trading_calendar)

        entries.append(
            AccrualPeriodEntry(
                period_index=idx,
                unadjusted_start=bound.start_date,
                unadjusted_end=bound.end_date,
                accrual_start=adj_start,
                accrual_end=adj_end,
                unadjusted_payment_date=unadj_pay,
                payment_date=adj_pay,
                day_count_convention=dc_label,
                year_fraction=yf,
                calendar_days=(adj_end - adj_start).days,
                is_stub=bound.is_stub,
                stub_position=bound.stub_position,
            )
        )
    return tuple(entries)
