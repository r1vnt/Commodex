"""Resolve contractual tenors once against an explicit Calendar context."""

import re
from datetime import timedelta

from ....core.calendar.calendar_days import start_of_week
from ....core.calendar.periods.enums import PeriodPurpose
from ....core.calendar.periods.profiles import operational_day
from ....core.calendar.periods.resolution import resolve_pricing_period
from ....core.calendar.periods.types import PricingPeriod, PricingPeriodContext, PricingPeriodProfile
from ....core.calendar.tenors import ISOWeek
from ....core.calendar.types import DateRange, DeliveryPeriod
from ..exceptions import ForwardValidationError
from .annual import YEAR_CODES
from .irregular import custom_interval
from .seasonal import Season


def resolve_forward_tenor(value, *, context: PricingPeriodContext, purpose=PeriodPurpose.DELIVERY):
    """Use a concrete profile for forward aliases and Calendar for market rules."""
    purpose = PeriodPurpose(purpose)
    if isinstance(value, PricingPeriod):
        if value.purpose != purpose:
            raise ForwardValidationError("Period purpose conflicts with contractual use")
        return value
    if not isinstance(context, PricingPeriodContext):
        raise ForwardValidationError("Supply a Calendar context with an explicit reference timestamp")
    profile = context.period_profile
    if not isinstance(profile, PricingPeriodProfile):
        raise ForwardValidationError("Supply a resolved Calendar period profile")
    if isinstance(value, DeliveryPeriod):
        if purpose != PeriodPurpose.DELIVERY or value.timezone != profile.timezone:
            raise ForwardValidationError("Incompatible delivery period or timezone")
        value = value.interval
    if isinstance(value, str):
        token = value.strip().upper()
        if match := re.fullmatch(r"W\+(\d+)", token):
            day = operational_day(context.reference_timestamp, profile)
            start = start_of_week(day, week_start=profile.week_start) + timedelta(weeks=int(match[1]))
            value = (ISOWeek(*start.isocalendar()[:2]) if profile.week_start == 0
                     else DateRange(start, start + timedelta(weeks=1)))
        elif match := re.fullmatch(r"(CAL|GY|WY|CY|MY|FY|SUMMER|WINTER)\s*(\d{4})", token):
            code, year = match[1], int(match[2])
            value = YEAR_CODES[code](year) if code in YEAR_CODES else Season(year, code)
        elif token == "BALQ":
            value = "BOQ"
    return resolve_pricing_period(custom_interval(value), context=context,
                                  profile=profile, purpose=purpose)
