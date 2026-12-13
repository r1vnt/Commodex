from datetime import date, datetime
from decimal import Decimal

import pytest

from commodex.core.conventions.day_count import (
    actual_actual_afb,
    actual_actual_icma,
    actual_actual_isda,
    actual_actual_year,
)


def test_isda_splits_at_january_first():
    result = actual_actual_isda(date(2023, 12, 31), date(2024, 1, 2))
    assert result == Decimal(731) / (365 * 366)
    assert actual_actual_isda(date(1999, 1, 1), date(2025, 1, 1)) == 26
    assert actual_actual_isda(date(1900, 2, 28), date(1900, 3, 1)) == Decimal(1) / 365


def test_afb_counts_back_from_end_and_excludes_residual_end():
    leap = date(2024, 2, 29)
    assert actual_actual_afb(date(2024, 2, 28), leap) == Decimal(1) / 365
    assert actual_actual_afb(leap, date(2024, 3, 1)) == Decimal(1) / 366
    assert actual_actual_afb(date(2020, 2, 28), date(2024, 2, 28)) == 4
    assert actual_actual_afb(date(2024, 2, 1), date(2025, 3, 1)) == Decimal(395) / 366


def test_anniversary_year_uses_original_leap_anchor():
    first = date(2020, 2, 29)
    assert actual_actual_year(first, date(2021, 2, 28)) == 1
    assert actual_actual_year(first, date(2024, 2, 28)) == Decimal(4 * 366 - 1) / 366
    assert actual_actual_year(first, date(2024, 2, 29)) == 4
    assert actual_actual_year(date(2023, 8, 1), date(2023, 8, 2)) == Decimal(1) / 366
    assert actual_actual_year(date(9999, 12, 30), date.max) == Decimal(1) / 366


A = date(2023, 8, 31)
B = date(2024, 2, 29)
C = date(2024, 8, 31)


@pytest.mark.parametrize(("first", "last", "anchors", "numerator", "denominator"), [
    (A, B, {"reference_start": A, "reference_end": B}, 1, 2),
    (date(2024, 2, 1), B, {"reference_end": B}, 28, 364),
    (date(2024, 2, 1), C, {"reference_end": C}, 182 + 28, 364),
    (B, date(2024, 3, 31), {"reference_start": B}, 31, 368),
    (A, date(2024, 3, 31), {"reference_start": A}, 184 + 31, 368),
])
def test_icma_regular_and_first_and_final_stubs(first, last, anchors, numerator, denominator):
    expected = Decimal(numerator) / denominator
    assert actual_actual_icma(first, last, frequency=2, end_of_month=True, **anchors) == expected
    assert actual_actual_icma(
        first, last, frequency=2, reference_periods=[(A, B), (B, C)]
    ) == expected


@pytest.mark.parametrize("frequency", [1, 2, 3, 4, 6, 12])
def test_icma_no_roll_drift_over_february(frequency):
    first = date(2022, 8, 30)
    last = date(2026, 8, 30)
    assert actual_actual_icma(first, last, frequency=frequency, reference_start=first) == 4


def test_explicit_weekly_periods():
    first, last = date(2024, 1, 1), date(2024, 1, 8)
    assert actual_actual_icma(
        first, last, frequency=52, reference_periods=[(first, last)]
    ) == Decimal(1) / 52


@pytest.mark.parametrize("kwargs", [
    {}, {"reference_start": A, "reference_end": C},
    {"reference_periods": [(A, B)]}, {"reference_periods": [(A, C), (B, C)]},
    {"reference_periods": [(A, B), (date(2024, 3, 1), C)]},
    {"reference_start": A, "reference_periods": [(A, B), (B, C)]},
])
def test_icma_invalid_schedule(kwargs):
    with pytest.raises(ValueError):
        actual_actual_icma(A, C, frequency=2, **kwargs)


@pytest.mark.parametrize(("function", "kwargs"), [
    (actual_actual_isda, {}), (actual_actual_afb, {}), (actual_actual_year, {}),
    (actual_actual_icma, {"frequency": 2, "reference_start": A}),
])
def test_signed_intervals_and_civil_dates(function, kwargs):
    assert function(A, A, **kwargs) == 0
    assert function(B, A, **kwargs) == -function(A, B, **kwargs)
    with pytest.raises(TypeError):
        function(datetime(2023, 8, 31), B, **kwargs)
