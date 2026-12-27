"""Payment and notice dates.

A payment date is the period's last day (or first day, if paid in advance)
moved by the leg's payment lag and then adjusted onto the payment calendar's
business days. Adjusting the payment date never moves the calculation
period: the calculation dates change only if the leg's own
``accrual_adjustment`` says so.

Some agreements also need an invoice or notice before payment.
:class:`NoticeRule` places it a number of business days after the period
ends, or before the payment date. A notice after its payment date is refused.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from ....core.calendar import business_days as bd
from ...cashflows.schedules.payment_lags import PaymentLag, apply_payment_lag
from ..exceptions import InvalidSwapScheduleError

__all__ = ["NoticeAnchor", "NoticeRule", "notice_date", "payment_dates"]


class NoticeAnchor(StrEnum):
    PERIOD_END = "period_end"  # notice N business days after the period's last day
    PAYMENT_DATE = "payment_date"  # notice N business days before payment


@dataclass(frozen=True, slots=True, kw_only=True)
class NoticeRule:
    """When the invoice or notice for a period is due."""

    business_days: int
    anchor: NoticeAnchor = NoticeAnchor.PERIOD_END
    description: str | None = None

    def __post_init__(self):
        if isinstance(self.business_days, bool) or not isinstance(self.business_days, int) \
                or self.business_days < 0:
            raise InvalidSwapScheduleError("business_days is a whole number of days, zero or more")
        object.__setattr__(self, "anchor", NoticeAnchor(self.anchor))


def payment_dates(lag: PaymentLag, start: date, end: date, *, in_advance: bool = False,
                  calendar=None) -> tuple[date, date]:
    """The unadjusted and adjusted payment dates of the period ``[start, end]``."""
    return apply_payment_lag(start if in_advance else end, lag, calendar=calendar)


def notice_date(rule: NoticeRule, period_end: date, payment_date: date, *, calendar=None) -> date:
    """The notice date for a period; refused if it would fall after payment."""
    if rule.anchor is NoticeAnchor.PERIOD_END:
        day = bd.add_business_days(period_end, rule.business_days, calendar) if rule.business_days else period_end
    else:
        day = (bd.add_business_days(payment_date, -rule.business_days, calendar) if rule.business_days
               else payment_date)
    if day > payment_date:
        raise InvalidSwapScheduleError(
            f"The notice for the period ending {period_end} would fall on {day}, after its payment on {payment_date}")
    return day
