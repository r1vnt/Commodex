from datetime import date
from decimal import Decimal

from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.conventions.day_count import (
    DayCountCalculator,
    DayCountConvention,
    DayCountDefinition,
    DayCountRegistry,
    DayCountRegistryProtocol,
    DayCountResolver,
    YearFractionCalculator,
    actual_360,
    actual_days,
)
from commodex.core.conventions.day_count.protocols import BusinessCalendarProtocol


def test_builtin_types_satisfy_protocols():
    definition = DayCountRegistry().get("ACT/360")
    assert isinstance(definition, DayCountDefinition)
    assert isinstance(actual_360, YearFractionCalculator)
    assert isinstance(actual_days, DayCountCalculator)
    assert isinstance(DayCountRegistry(), DayCountRegistryProtocol)
    assert isinstance(DayCountRegistry(), DayCountResolver)


def test_duck_typed_resolver_and_definition():
    class Fixed:
        convention_id = "FIXED/1"

        @staticmethod
        def year_fraction(start: date, end: date) -> Decimal:
            return Decimal(1)

        day_count = staticmethod(actual_days)

    class Lookup:
        def get(self, convention_id: str):
            return Fixed()

    assert isinstance(Fixed(), DayCountDefinition)
    assert isinstance(Lookup(), DayCountResolver)
    assert not isinstance(Lookup(), DayCountRegistryProtocol)
    assert not isinstance(object(), DayCountDefinition)
    assert isinstance(DayCountConvention("X", actual_360), DayCountDefinition)


def test_business_calendar_protocol_is_calendars():
    assert BusinessCalendarProtocol.__module__ == "commodex.core.calendar.protocols"
    assert BusinessDayCalendar is not None
