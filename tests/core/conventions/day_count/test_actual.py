from datetime import date, datetime
from decimal import Decimal
from fractions import Fraction

import pytest

from commodex.core.conventions import day_count as dc


START = date(2024, 2, 28)
LEAP = date(2024, 2, 29)
END = date(2024, 3, 1)


@pytest.mark.parametrize(("function", "basis", "divisor"), [
    (dc.actual_360, "ACT/360", 360),
    (dc.actual_364, "ACT/364", 364),
    (dc.actual_365_fixed, "ACT/365 Fixed", 365),
    (dc.actual_365_25, "ACT/365.25", Decimal("365.25")),
    (dc.actual_365_actual, "ACT/365 Actual", 366),
])
def test_actual_bases(function, basis, divisor):
    assert dc.actual_days(START, END) == 2
    expected = Decimal(2) / divisor
    assert function(START, END) == expected
    assert dc.year_fraction(START, END, basis) == expected
    assert function(END, START) == -expected
    assert function(START, START) == 0


def test_leap_day_boundaries_and_centuries():
    assert dc.actual_365_actual(START, LEAP) == Decimal(1) / 366
    assert dc.actual_365_actual(LEAP, END) == Decimal(1) / 365
    assert dc.actual_365_actual(date(1900, 2, 28), date(1900, 3, 1)) == Decimal(1) / 365
    assert dc.actual_365_actual(date(2000, 2, 28), date(2000, 3, 1)) == Decimal(2) / 366


def test_frequency_changes_leap_rule():
    assert dc.actual_365_leap(LEAP, END, frequency=1) == Decimal(1) / 365
    assert dc.actual_365_leap(LEAP, END, frequency=2) == Decimal(1) / 366
    assert dc.actual_365_leap(START, LEAP, frequency=1) == Decimal(1) / 366
    assert dc.actual_365_leap(END, LEAP, frequency=2) == Decimal(-1) / 366


def test_partial_accrual_uses_scheduled_coupon_only_for_denominator():
    start, end = date(2023, 12, 1), date(2023, 12, 31)
    assert dc.year_fraction(
        start, end, "ACT/365L", frequency=4, next_coupon_date=date(2024, 1, 15)
    ) == Decimal(30) / 366
    assert dc.actual_365_leap(
        start, end, frequency=1, next_coupon_date=LEAP
    ) == Decimal(30) / 366
    assert dc.actual_365_leap(
        start, end, frequency=1, next_coupon_date=START
    ) == Decimal(30) / 365


def test_invalid_schedule_and_dates():
    with pytest.raises(ValueError, match="frequency"):
        dc.year_fraction(START, END, "ACT/365L")
    with pytest.raises(ValueError):
        dc.actual_365_leap(START, END, frequency=0)
    with pytest.raises(TypeError):
        dc.actual_365_leap(START, END, frequency=True)
    with pytest.raises(ValueError):
        dc.actual_365_leap(START, END, frequency=2, next_coupon_date=LEAP)
    with pytest.raises(TypeError):
        dc.actual_days(datetime(2024, 2, 28), END)
    with pytest.raises(ValueError):
        dc.year_fraction(START, END, "ACT/360", frequency=2)


def test_custom_denominator():
    assert dc.year_fraction(START, END, denominator=2.5) == Decimal("0.8")
    assert dc.actual_custom(START, END, Fraction(5, 2)) == Decimal("0.8")
    assert dc.actual_365_25(date(2020, 1, 1), date(2024, 1, 1)) == 4


@pytest.mark.parametrize("value", [0, -1, Decimal("NaN"), float("inf"), Fraction(-1, 2)])
def test_invalid_denominator(value):
    with pytest.raises(ValueError):
        dc.actual_custom(START, END, value)


@pytest.mark.parametrize("value", [True, "360", None])
def test_invalid_denominator_type(value):
    with pytest.raises(TypeError):
        dc.actual_custom(START, END, value)
