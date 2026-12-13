from datetime import date
from decimal import Decimal
from fractions import Fraction

import pytest

from commodex.core.calendar.business_days import BusinessDayCalendar, business_date_range
from commodex.core.conventions.day_count import (
    AnnualisationBasis as Basis,
    annualisation_factor,
    annualise_volatility,
    square_root_of_time_factor,
)


@pytest.mark.parametrize(("basis", "expected"), [
    (Basis.TRADING_252, 252), (Basis.BUSINESS_260, 260),
    (Basis.DAYS_360, 360), (Basis.DAYS_365, 365), (Basis.DAYS_366, 366),
    (Basis.WEEKLY, 52), (Basis.MONTHLY, 12),
])
def test_fixed_frequencies_return_counts(basis, expected):
    assert annualisation_factor(basis) == Decimal(expected)
    assert annualisation_factor(str(expected)) == annualisation_factor(expected)


def test_actual_eligibility_uses_supplied_reference_year():
    calendar = BusinessDayCalendar(holidays={date(2024, 1, 1)})
    days = business_date_range(date(2024, 1, 1), date(2025, 1, 1), calendar=calendar)
    assert annualisation_factor(Basis.ACTUAL_ELIGIBLE, eligible_periods=len(days)) == 261


def test_custom_frequency_and_explicit_scaling():
    assert annualisation_factor(Basis.CUSTOM, frequency=Fraction(1461, 4)) == Decimal("365.25")
    assert annualisation_factor(365.25) == Decimal("365.25")
    n = annualisation_factor(Basis.TRADING_252)
    assert square_root_of_time_factor(n) == Decimal(252).sqrt()
    assert annualise_volatility(0.02, n, scaling=square_root_of_time_factor) == Decimal("0.02") * n.sqrt()
    assert annualise_volatility(0.02, n, scaling=lambda count: count / 21) == Decimal("0.24")
    assert annualise_volatility(0, n, scaling=square_root_of_time_factor) == 0
    with pytest.raises(TypeError):
        annualise_volatility(0.02, n)


@pytest.mark.parametrize("invalid", [0, -1, True, float("inf"), Decimal("NaN")])
def test_invalid_frequency(invalid):
    with pytest.raises((TypeError, ValueError)):
        annualisation_factor(invalid)


def test_ambiguous_or_missing_inputs():
    with pytest.raises(ValueError):
        annualisation_factor(Basis.ACTUAL_ELIGIBLE)
    with pytest.raises(TypeError):
        annualisation_factor(Basis.ACTUAL_ELIGIBLE, eligible_periods=1.5)
    with pytest.raises(ValueError):
        annualisation_factor(Basis.CUSTOM)
    with pytest.raises(ValueError):
        annualisation_factor(Basis.WEEKLY, frequency=53)
    with pytest.raises(ValueError):
        annualisation_factor(252, eligible_periods=253)
    with pytest.raises(ValueError):
        annualise_volatility(-0.01, 252, scaling=square_root_of_time_factor)
    with pytest.raises(ValueError):
        annualise_volatility(0.01, 252, scaling=lambda n: -1)
