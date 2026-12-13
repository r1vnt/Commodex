"""Payment lag conventions explicitly distinguishing calendar-day vs. business-day lags.

Supplies the contractual lag rule and projects directly to
:class:`commodex.core.calendar.settlement_calendars.SettlementLagRule` so
``calendar/settlement_calendars.py`` resolves actual payment due dates.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import cast

from ...calendar.enums import BusinessDayConvention, EndOfMonthPolicy
from ...calendar.settlement_calendars import (
    LatePublicationPolicy,
    SettlementCountingBasis,
    SettlementLagRule,
)
from .enums import PaymentLagUnit

__all__ = [
    "PaymentLagRule",
    "business_days_lag",
    "calendar_days_lag",
    "following_month_day_lag",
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


def _exact_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    return value


@dataclass(frozen=True, slots=True)
class PaymentLagRule:
    """Contractual lag separating calendar-day offsets from business-day offsets."""

    unit: PaymentLagUnit | str = PaymentLagUnit.BUSINESS_DAYS
    days: int = 0
    day_of_month: int | None = None
    month_offset: int = 1
    holiday_adjustment: BusinessDayConvention | str = BusinessDayConvention.FOLLOWING
    end_of_month_policy: EndOfMonthPolicy | str = EndOfMonthPolicy.CLAMP
    late_publication_policy: LatePublicationPolicy | str = LatePublicationPolicy.KEEP_SCHEDULED
    calendar_id: str | None = None
    description: str = ""

    def __post_init__(self) -> None:
        unit = PaymentLagUnit(self.unit)
        object.__setattr__(self, "unit", unit)
        days = _exact_int(self.days, "days")
        month_offset = _exact_int(self.month_offset, "month_offset")
        object.__setattr__(
            self, "holiday_adjustment", BusinessDayConvention.from_wire(self.holiday_adjustment)
        )
        object.__setattr__(
            self, "end_of_month_policy", EndOfMonthPolicy.from_wire(self.end_of_month_policy)
        )
        object.__setattr__(
            self,
            "late_publication_policy",
            LatePublicationPolicy.from_wire(self.late_publication_policy),
        )
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")

        if unit is PaymentLagUnit.SAME_DAY:
            if days != 0 or self.day_of_month is not None:
                raise ValueError("SAME_DAY lag requires days=0 and day_of_month=None")
        elif unit is PaymentLagUnit.DAY_OF_FOLLOWING_MONTH:
            if (
                self.day_of_month is None
                or isinstance(self.day_of_month, bool)
                or not isinstance(self.day_of_month, int)
                or not 1 <= self.day_of_month <= 31
            ):
                raise ValueError("DAY_OF_FOLLOWING_MONTH requires day_of_month in 1..31")
            if days != 0:
                raise ValueError("DAY_OF_FOLLOWING_MONTH uses day_of_month/month_offset, not days")
        elif unit is PaymentLagUnit.BUSINESS_DAY_OF_FOLLOWING_MONTH:
            idx = self.day_of_month if self.day_of_month is not None else days
            if isinstance(idx, bool) or not isinstance(idx, int) or idx == 0:
                raise ValueError(
                    "BUSINESS_DAY_OF_FOLLOWING_MONTH requires a non-zero integer index"
                )
        elif self.day_of_month is not None:
            raise ValueError(f"day_of_month is not applicable to unit={unit.value!r}")

        _ = month_offset

    @property
    def is_business_day_lag(self) -> bool:
        return cast(PaymentLagUnit, self.unit) in {
            PaymentLagUnit.BUSINESS_DAYS,
            PaymentLagUnit.BUSINESS_DAY_OF_FOLLOWING_MONTH,
        }

    @property
    def is_calendar_day_lag(self) -> bool:
        return cast(PaymentLagUnit, self.unit) in {
            PaymentLagUnit.CALENDAR_DAYS,
            PaymentLagUnit.DAY_OF_FOLLOWING_MONTH,
        }

    def to_calendar_lag_rule(self, *, rule_id: str | None = None) -> SettlementLagRule:
        """Project to :class:`commodex.core.calendar.settlement_calendars.SettlementLagRule`."""
        unit = cast(PaymentLagUnit, self.unit)
        basis_map = {
            PaymentLagUnit.SAME_DAY: SettlementCountingBasis.ANCHOR_DATE,
            PaymentLagUnit.CALENDAR_DAYS: SettlementCountingBasis.CALENDAR_DAYS,
            PaymentLagUnit.BUSINESS_DAYS: SettlementCountingBasis.SETTLEMENT_BUSINESS_DAYS,
            PaymentLagUnit.DAY_OF_FOLLOWING_MONTH: SettlementCountingBasis.DAY_OF_FOLLOWING_MONTH,
            PaymentLagUnit.BUSINESS_DAY_OF_FOLLOWING_MONTH: (
                SettlementCountingBasis.BUSINESS_DAY_OF_FOLLOWING_MONTH
            ),
        }
        return SettlementLagRule(
            counting_basis=basis_map[unit],
            offset=self.days,
            day_of_month=self.day_of_month,
            month_offset=self.month_offset,
            holiday_adjustment=cast(BusinessDayConvention, self.holiday_adjustment),
            end_of_month_policy=cast(EndOfMonthPolicy, self.end_of_month_policy),
            late_publication_policy=cast(LatePublicationPolicy, self.late_publication_policy),
            rule_id=rule_id,
        )


def calendar_days_lag(
    days: int,
    *,
    holiday_adjustment: BusinessDayConvention | str = BusinessDayConvention.FOLLOWING,
    calendar_id: str | None = None,
    description: str = "",
) -> PaymentLagRule:
    """Create an explicit calendar-day payment lag (e.g., Net 30 calendar days)."""
    return PaymentLagRule(
        unit=PaymentLagUnit.CALENDAR_DAYS,
        days=days,
        holiday_adjustment=holiday_adjustment,
        calendar_id=calendar_id,
        description=description,
    )


def business_days_lag(
    days: int,
    *,
    holiday_adjustment: BusinessDayConvention | str = BusinessDayConvention.FOLLOWING,
    calendar_id: str | None = None,
    description: str = "",
) -> PaymentLagRule:
    """Create an explicit business-day payment lag (e.g., T+2 or 5 business days after B/L)."""
    return PaymentLagRule(
        unit=PaymentLagUnit.BUSINESS_DAYS,
        days=days,
        holiday_adjustment=holiday_adjustment,
        calendar_id=calendar_id,
        description=description,
    )


def following_month_day_lag(
    day_of_month: int,
    *,
    month_offset: int = 1,
    business_day: bool = False,
    holiday_adjustment: BusinessDayConvention | str = BusinessDayConvention.FOLLOWING,
    calendar_id: str | None = None,
    description: str = "",
) -> PaymentLagRule:
    """Create a payment rule for the Nth calendar or business day of the following month (e.g. 20th of M+1)."""
    return PaymentLagRule(
        unit=(
            PaymentLagUnit.BUSINESS_DAY_OF_FOLLOWING_MONTH
            if business_day
            else PaymentLagUnit.DAY_OF_FOLLOWING_MONTH
        ),
        days=0,
        day_of_month=day_of_month,
        month_offset=month_offset,
        holiday_adjustment=holiday_adjustment,
        calendar_id=calendar_id,
        description=description,
    )
