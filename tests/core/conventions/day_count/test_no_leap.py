from datetime import date, datetime
from decimal import Decimal
from fractions import Fraction

import pytest

from commodex.core.conventions import IntervalBoundary
from commodex.core.conventions.day_count import (
    no_leap_360,
    no_leap_365,
    no_leap_custom,
    no_leap_days,
)

BEFORE = date(2024, 2, 28)
LEAP = date(2024, 2, 29)
AFTER = date(2024, 3, 1)


@pytest.mark.parametrize(("boundary", "counts"), [
    (IntervalBoundary.RIGHT_CLOSED, (0, 1, 1, 0)),
    (IntervalBoundary.LEFT_CLOSED, (1, 0, 1, 0)),
    (IntervalBoundary.OPEN, (0, 0, 0, 0)),
    (IntervalBoundary.CLOSED, (1, 1, 2, 1)),
])
def test_boundaries(boundary, counts):
    intervals = [(BEFORE, LEAP), (LEAP, AFTER), (BEFORE, AFTER), (AFTER, AFTER)]
    for (start, end), count in zip(intervals, counts, strict=True):
        assert no_leap_days(start, end, boundary=boundary) == count
        assert no_leap_360(start, end, boundary=boundary) == Decimal(count) / 360
        assert no_leap_365(start, end, boundary=boundary.value) == Decimal(count) / 365
        if start != end:
            assert no_leap_days(end, start, boundary=boundary) == -count
    assert no_leap_days(LEAP, LEAP, boundary=boundary) == 0


def test_default_and_custom_denominator():
    assert no_leap_days(BEFORE, LEAP) == 0
    assert no_leap_days(LEAP, AFTER) == 1
    assert no_leap_custom(BEFORE, AFTER, Fraction(5, 2)) == Decimal("0.4")
    assert no_leap_custom(AFTER, BEFORE, 2.5) == Decimal("-0.4")


def test_centuries_and_multiple_leap_days():
    assert no_leap_days(date(1900, 2, 28), date(1900, 3, 1)) == 1
    assert no_leap_days(date(2000, 2, 28), date(2000, 3, 1)) == 1
    assert no_leap_365(date(1899, 1, 1), date(2101, 1, 1)) == 202
    assert no_leap_days(date.min, date.max, boundary="closed") == 9999 * 365


@pytest.mark.parametrize("invalid", [0, -1, float("inf"), Decimal("NaN")])
def test_invalid_denominator_even_for_zero_numerator(invalid):
    with pytest.raises(ValueError):
        no_leap_custom(BEFORE, LEAP, invalid)


def test_invalid_inputs():
    with pytest.raises(TypeError):
        no_leap_custom(BEFORE, AFTER, True)
    with pytest.raises(TypeError):
        no_leap_days(datetime(2024, 2, 28), AFTER)
    with pytest.raises(ValueError):
        no_leap_days(BEFORE, AFTER, boundary="unknown")
