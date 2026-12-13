from datetime import date, datetime
from decimal import Decimal
from functools import partial

import pytest

from commodex.core.conventions import day_count as dc


@pytest.mark.parametrize(("function", "counts"), [
    (dc.thirty_360_isda, (32, 30, 33, 361, 29, 30)),
    (dc.thirty_u_360, (32, 30, 30, 360, 29, 30)),
    (dc.thirty_u_360_eom, (32, 30, 30, 360, 29, 30)),
    (dc.thirty_e_360, (31, 30, 32, 361, 29, 30)),
    (partial(dc.thirty_e_360_isda, is_maturity=False), (31, 30, 30, 360, 30, 30)),
    (dc.thirty_e_plus_360, (32, 31, 33, 361, 29, 30)),
    (dc.thirty_360_nasd, (32, 30, 33, 361, 29, 30)),
    (dc.thirty_360_psa, (32, 30, 30, 359, 29, 30)),
    (dc.thirty_e_365, (31, 30, 30, 360, 30, 30)),
])
def test_adjusted_counts(function, counts):
    intervals = [
        (date(2023, 11, 29), date(2023, 12, 31)),
        (date(2023, 11, 30), date(2023, 12, 31)),
        (date(2023, 2, 28), date(2023, 3, 31)),
        (date(2023, 2, 28), date(2024, 2, 29)),
        (date(2024, 1, 31), date(2024, 2, 29)),
        (date(2023, 12, 31), date(2024, 1, 30)),
    ]
    divisor = 365 if function is dc.thirty_e_365 else 360
    for (start, end), count in zip(intervals, counts, strict=True):
        expected = Decimal(count) / divisor
        assert function(start, end) == expected
        assert function(end, start) == -expected
        assert function(end, end) == 0
    with pytest.raises(TypeError):
        function(datetime(2024, 1, 1), date(2024, 2, 1))


@pytest.mark.parametrize(("year", "day"), [(2023, 28), (2024, 29), (2100, 28)])
def test_february_maturity(year, day):
    start, end = date(year, 1, 31), date(year, 2, day)
    calc = dc.thirty_e_360_isda
    assert calc(start, end, maturity_date=end) == Decimal(day) / 360
    assert calc(start, end, is_maturity=True) == Decimal(day) / 360
    assert calc(start, end, maturity_date=date(year, 3, 31)) == Decimal(30) / 360
    assert calc(end, end) == 0
    with pytest.raises(ValueError, match="maturity"):
        calc(start, end)
    with pytest.raises(ValueError, match="Conflicting"):
        calc(start, end, maturity_date=end, is_maturity=False)


def test_us_schedule_flag_and_leap_day():
    end = date(2024, 3, 31)
    leap = date(2024, 2, 29)
    assert dc.thirty_u_360(leap, end, end_of_month=False) == Decimal(32) / 360
    assert dc.thirty_u_360(leap, end, end_of_month=True) == Decimal(30) / 360
    assert dc.thirty_u_360(date(2024, 2, 28), end) == Decimal(33) / 360
    with pytest.raises(TypeError):
        dc.thirty_u_360(leap, end, end_of_month=1)


def test_december_rollover_at_date_limit():
    start = date(9999, 12, 29)
    assert dc.thirty_e_plus_360(start, date.max) == Decimal(2) / 360
    assert dc.thirty_360_nasd(start, date.max) == Decimal(2) / 360
    assert dc.thirty_e_360_isda(start, date.max, is_maturity=True) == Decimal(1) / 360
