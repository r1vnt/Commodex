"""Project exact delivery intervals onto Base's inclusive delivery dates."""

from datetime import timedelta

from ....core.calendar.periods.profiles import operational_day
from ....core.calendar.types import DeliveryPeriod, TimeInterval
from .tenors import resolve_forward_tenor


def resolve_delivery_period(value, *, context):
    return resolve_forward_tenor(value, context=context)


def delivery_dates(period):
    return (operational_day(period.start, period.profile),
            operational_day(period.end - timedelta(microseconds=1), period.profile))


def as_delivery_period(period, *, location=None):
    return DeliveryPeriod(TimeInterval(period.start, period.end), commodity=period.commodity_id,
                          delivery_location=location, timezone=period.timezone,
                          profile=period.profile_id, tenor_label=period.period_id)
