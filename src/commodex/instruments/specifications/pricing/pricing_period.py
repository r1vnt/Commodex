"""Declarative pricing-period specifications delegating date generation to Calendar."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import cast

from ....core.calendar.business_days import (
    BusinessDayCalendar,
    business_date_range,
    is_business_day,
    offset_business_days,
)
from ....core.calendar.provenance import freeze_audit_value
from ....core.calendar.types import CalendarDefinition, DateRange, YearMonth
from ..identifiers import _text
from .enums import PricingPeriodAnchor, WindowBoundStyle, WindowOffsetUnit

__all__ = [
    "PricingPeriodSpecification",
    "ResolvedPricingPeriod",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_int(value: object, name: str, *, allow_negative: bool = True) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if not allow_negative and value < 0:
        raise ValueError(f"{name} cannot be negative")
    return value


def _exact_date(value: object, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact date")
    return value


@dataclass(frozen=True, slots=True)
class ResolvedPricingPeriod:
    """Calendar-resolved pricing window bound to concrete observation dates."""

    specification: PricingPeriodSpecification
    anchor_date: date
    period: DateRange
    observation_dates: tuple[date, ...]
    calendar_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.specification, PricingPeriodSpecification):
            raise TypeError("specification must be a PricingPeriodSpecification")
        _exact_date(self.anchor_date, "anchor_date")
        if not isinstance(self.period, DateRange):
            raise TypeError("period must be a DateRange")
        obs = tuple(sorted({_exact_date(d, "observation_dates[]") for d in self.observation_dates}))
        if not obs:
            raise ValueError("observation_dates must contain at least one date")
        object.__setattr__(self, "observation_dates", obs)
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))


@dataclass(frozen=True, slots=True)
class PricingPeriodSpecification:
    """Declarative specification of a pricing window anchored to a contractual event or period.

    Defines the anchor relationship, offsets, lag, and calendar reference; actual
    observation dates are delegated to :mod:`commodex.core.calendar`.
    """

    anchor: PricingPeriodAnchor | str
    bound_style: WindowBoundStyle | str = WindowBoundStyle.FULL_PERIOD
    offset_before: int = 0
    offset_after: int = 0
    lag_periods: int = 0
    averaging_periods: int = 1
    offset_unit: WindowOffsetUnit | str = WindowOffsetUnit.PRICING_DAYS
    include_anchor_date: bool = True
    calendar_id: str | None = None
    custom_event_name: str | None = None
    description: str = ""
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        anchor = PricingPeriodAnchor(self.anchor)
        object.__setattr__(self, "anchor", anchor)
        object.__setattr__(self, "bound_style", WindowBoundStyle(self.bound_style))
        _exact_int(self.offset_before, "offset_before", allow_negative=False)
        _exact_int(self.offset_after, "offset_after", allow_negative=False)
        _exact_int(self.lag_periods, "lag_periods", allow_negative=False)
        avg = _exact_int(self.averaging_periods, "averaging_periods", allow_negative=False)
        if avg < 1:
            raise ValueError("averaging_periods must be at least 1")
        object.__setattr__(self, "offset_unit", WindowOffsetUnit(self.offset_unit))
        if type(self.include_anchor_date) is not bool:
            raise TypeError("include_anchor_date must be a bool")
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        custom = _opt_text(self.custom_event_name, "custom_event_name")
        if anchor is PricingPeriodAnchor.CUSTOM_EVENT and custom is None:
            raise ValueError("custom_event_name is required when anchor='custom_event'")
        if anchor is not PricingPeriodAnchor.CUSTOM_EVENT and custom is not None:
            raise ValueError("custom_event_name is only allowed when anchor='custom_event'")
        object.__setattr__(self, "custom_event_name", custom)
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        if not isinstance(self.parameters, Mapping):
            raise TypeError("parameters must be a Mapping")
        object.__setattr__(self, "parameters", cast(Mapping[str, object], freeze_audit_value(self.parameters)))

    def resolve_dates(
        self,
        anchor_date: date,
        calendar: CalendarDefinition | BusinessDayCalendar,
        *,
        anchor_period: DateRange | None = None,
    ) -> ResolvedPricingPeriod:
        """Delegate pricing-period date generation to Commodex Calendar."""
        _exact_date(anchor_date, "anchor_date")
        if not isinstance(calendar, (CalendarDefinition, BusinessDayCalendar)):
            raise TypeError("calendar must be a CalendarDefinition or BusinessDayCalendar")
        cal_id = calendar.calendar_id if isinstance(calendar, CalendarDefinition) else None
        if self.calendar_id is not None and cal_id is not None and cal_id != self.calendar_id:
            raise ValueError(
                f"Calendar {cal_id!r} does not match specification calendar_id {self.calendar_id!r}"
            )

        if self.bound_style in (WindowBoundStyle.FULL_PERIOD, WindowBoundStyle.LAGGED_PERIOD):
            if anchor_period is not None and self.lag_periods == 0:
                if not isinstance(anchor_period, DateRange):
                    raise TypeError("anchor_period must be a DateRange")
                period = anchor_period
            else:
                month_shift = -self.lag_periods * (3 if self.offset_unit is WindowOffsetUnit.QUARTERS else 1)
                start_ym = YearMonth.from_date(anchor_date).shift_months(month_shift)
                span_months = self.averaging_periods * (3 if self.offset_unit is WindowOffsetUnit.QUARTERS else 1)
                end_ym = start_ym.shift_months(span_months - 1)
                period = DateRange(start=start_ym.start_date, end=end_ym.end_date_exclusive)
            obs = tuple(business_date_range(period.start, period.end, calendar, include_start=True, include_end=False))
            if not obs:
                raise ValueError(
                    f"Calendar {cal_id or '<unnamed>'!r} produced no pricing days in {period}"
                )
            return ResolvedPricingPeriod(
                specification=self,
                anchor_date=anchor_date,
                period=period,
                observation_dates=obs,
                calendar_id=cal_id or self.calendar_id,
            )

        # Event-anchored windows (before, after, symmetric, explicit) delegated to Calendar
        if self.offset_unit is WindowOffsetUnit.CALENDAR_DAYS:
            start_day = anchor_date - timedelta(days=self.offset_before)
            end_day = anchor_date + timedelta(days=self.offset_after)
            days = tuple(
                start_day + timedelta(days=i)
                for i in range((end_day - start_day).days + 1)
            )
            obs = tuple(d for d in days if is_business_day(d, calendar))
        else:
            start_day = (
                offset_business_days(anchor_date, -self.offset_before, calendar)
                if self.offset_before > 0
                else anchor_date
            )
            end_day = (
                offset_business_days(anchor_date, self.offset_after, calendar)
                if self.offset_after > 0
                else anchor_date
            )
            obs = tuple(business_date_range(start_day, end_day, calendar, include_start=True, include_end=True))

        if not self.include_anchor_date:
            obs = tuple(d for d in obs if d != anchor_date)
        if not obs:
            raise ValueError(
                f"Calendar {cal_id or '<unnamed>'!r} produced no eligible observation dates around {anchor_date}"
            )
        period = DateRange(start=obs[0], end=obs[-1] + timedelta(days=1))
        return ResolvedPricingPeriod(
            specification=self,
            anchor_date=anchor_date,
            period=period,
            observation_dates=obs,
            calendar_id=cal_id or self.calendar_id,
        )
