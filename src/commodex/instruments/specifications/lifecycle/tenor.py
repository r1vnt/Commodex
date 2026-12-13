"""Absolute listing terms supplied by the contract or Calendar."""

from datetime import date

from ....core.calendar.tenors import DeliveryTenor, IntradayTenor
from ....core.calendar.types import DateRange, DeliveryPeriod, TimeInterval

ExplicitTenor = date | IntradayTenor | DeliveryPeriod | DateRange | TimeInterval


def as_calendar_tenor(value: ExplicitTenor):
    if type(value) is date or isinstance(value, IntradayTenor):
        return value
    if isinstance(value, (DeliveryPeriod, DateRange, TimeInterval)):
        if isinstance(value, (DateRange, TimeInterval)) and value.start == value.end:
            raise ValueError("Empty delivery tenor")
        return DeliveryTenor(value)
    raise TypeError("Expected a maturity date, intraday tenor or delivery period")
