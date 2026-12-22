"""Explicit delivery and pricing windows use half-open Calendar intervals."""

from datetime import date

from ....core.calendar.tenors import CustomTenor, DailyTenor
from ....core.calendar.types import DateRange


def custom_interval(value):
    if type(value) is date:
        return DailyTenor(value)
    if isinstance(value, DateRange):
        return CustomTenor(value.start, value.end)
    return value
