from datetime import date
from decimal import Decimal
from fractions import Fraction

import pytest

from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.conventions.day_count import (
    DayCountContext, bus_252, bus_custom, business_days, business_period_fraction, day_count, exposure, year_fraction,
)
from commodex.core.conventions.integration import bus_252_year_fraction

FRI = date(2026, 6, 5)
NEXT_FRI = date(2026, 6, 12)
HOLIDAY = date(2026, 6, 8)  # Monday
CAL = BusinessDayCalendar(holidays=frozenset({HOLIDAY}))


def test_business_days_are_signed_and_half_open():
    # Fri 5, Tue 9, Wed 10, Thu 11; the end date is excluded.
    assert business_days(FRI, NEXT_FRI, calendar=CAL) == 4
    assert business_days(NEXT_FRI, FRI, calendar=CAL) == -4
    assert business_days(FRI, FRI, calendar=CAL) == 0


def test_bus_252_and_bus_n():
    assert bus_252(FRI, NEXT_FRI, calendar=CAL) == Decimal(4) / 252
    assert bus_252(NEXT_FRI, FRI, calendar=CAL) == -Decimal(4) / 252
    assert bus_custom(FRI, NEXT_FRI, calendar=CAL, denominator=250) == Decimal(4) / 250
    assert bus_custom(FRI, NEXT_FRI, calendar=CAL, denominator=Fraction(1, 2)) == 8
    with pytest.raises(ValueError):
        bus_custom(FRI, NEXT_FRI, calendar=CAL, denominator=0)


def test_registered_through_public_api():
    assert year_fraction(FRI, NEXT_FRI, "BUS/252", calendar=CAL) == Decimal(4) / 252
    assert year_fraction(FRI, NEXT_FRI, "bus/n", calendar=CAL, denominator=260) == Decimal(4) / 260
    assert day_count(FRI, NEXT_FRI, "BUS/252", calendar=CAL) == 4
    result = exposure(FRI, NEXT_FRI, convention="BUS/252", calendar=CAL)
    assert (result.actual_days, result.convention_days) == (7, 4)
    assert result.year_fraction == Decimal(4) / 252
    with pytest.raises(ValueError, match="business-day convention"):
        exposure(FRI, NEXT_FRI, convention="ACT/360", calendar=CAL)


def test_context_calendar_feeds_business_conventions_only():
    ctx = DayCountContext(calendar=CAL)
    assert year_fraction(FRI, NEXT_FRI, "BUS/252", context=ctx) == Decimal(4) / 252
    assert year_fraction(FRI, NEXT_FRI, "ACT/360", context=ctx) == Decimal(7) / 360


def test_integration_bridge_delegates():
    assert bus_252_year_fraction(FRI, NEXT_FRI, calendar=CAL) == bus_252(FRI, NEXT_FRI, calendar=CAL)
    with pytest.raises(ValueError):
        bus_252_year_fraction(FRI, NEXT_FRI, calendar=CAL, denominator=0)


def test_calendar_and_types_are_required():
    with pytest.raises(ValueError, match="calendar"):
        business_days(FRI, NEXT_FRI, calendar=None)
    with pytest.raises(TypeError):
        business_days("2026-06-05", NEXT_FRI, calendar=CAL)  # type: ignore[arg-type]


def test_business_period_fraction_prorates_and_clips():
    june = (date(2026, 6, 1), date(2026, 7, 1))
    total = business_days(*june, calendar=CAL)  # 22 weekdays less one holiday
    assert total == 21
    assert business_period_fraction(FRI, NEXT_FRI, *june, calendar=CAL) == Decimal(4) / 21
    assert business_period_fraction(date(2026, 5, 1), date(2026, 8, 1), *june, calendar=CAL) == 1
    assert business_period_fraction(date(2026, 8, 1), date(2026, 9, 1), *june, calendar=CAL) == 0
    with pytest.raises(ValueError):
        business_period_fraction(NEXT_FRI, FRI, *june, calendar=CAL)
    with pytest.raises(ValueError, match="no business days"):
        business_period_fraction(HOLIDAY, HOLIDAY, HOLIDAY, date(2026, 6, 9), calendar=CAL)
