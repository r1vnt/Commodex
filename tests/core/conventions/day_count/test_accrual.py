from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from functools import partial

import pytest

from commodex.core.conventions import ConventionContext
from commodex.core.conventions import day_count as dc

START = date(2024, 1, 1)
CHANGE = START + timedelta(days=30)
END = CHANGE + timedelta(days=15)


@pytest.mark.parametrize("function", [
    dc.accrued_interest, dc.accrued_financing_costs, dc.accrued_storage_costs,
    dc.accrued_lease_charges, dc.accrued_capacity_charges,
])
def test_simple_charges(function):
    assert function(1200, 0.05, START, CHANGE, basis="ACT/360") == 5
    assert function(1200, Decimal("-0.05"), START, CHANGE, basis=360) == -5
    assert function(1200, 0.05, START, START, basis=360) == 0
    assert function(1200, 0, START, CHANGE, basis=360) == 0


def test_measured_physical_exposure():
    assert dc.simple_accrual(20, Decimal("1.25"), 23) == 575
    assert dc.simple_accrual(100, Fraction(1, 3), Fraction(3, 4)) == 25
    assert dc.accrued_storage_costs(
        quantity=50, rate=2, start=START, end=CHANGE, basis=dc.actual_days,
    ) == 3000


def test_piecewise_principal_and_rate_changes():
    periods = [
        dc.AccrualPeriod(START, CHANGE, 1200, Decimal("0.05"), "ACT/360"),
        dc.AccrualPeriod(CHANGE, END, 600, Decimal("-0.04"), "ACT/360"),
    ]
    assert dc.piecewise_accrual(periods) == 4
    assert dc.multi_period_accrual(iter(periods)) == 4
    assert dc.piecewise_accrual(periods, start=CHANGE) == -1
    assert dc.piecewise_accrual(periods, end=CHANGE) == 5
    assert dc.piecewise_accrual(periods, start=START + timedelta(days=15)) == Decimal("1.5")
    assert dc.partial_period_accrual(periods[0], start=CHANGE) == 0
    assert dc.partial_period_accrual(periods[0], end=END) == 5


def test_partial_recomputes_leap_basis():
    period = dc.AccrualPeriod(date(2024, 2, 27), date(2024, 3, 1), 365, 1, "ACT/365A")
    assert dc.partial_period_accrual(period, end=date(2024, 2, 28)) == 1
    assert dc.accrual_fraction(period.start, period.end, "NL/365") == Decimal(2) / 365
    assert dc.accrual_fraction(START, date(2024, 2, 1), "30E/360") == Decimal(30) / 360


def test_custom_basis_protocol_and_coupon_context():
    class Custom:
        def year_fraction(self, start, end, *, context=None):
            assert context.currency == "USD"
            return Fraction((end - start).days, 300)

    context = ConventionContext(currency="USD")
    assert dc.accrued_interest(100, 0.1, START, CHANGE, basis=Custom(), context=context) == 1
    coupon = partial(dc.actual_actual_icma, frequency=2, reference_start=START)
    assert dc.accrued_interest(100, 0.1, START, date(2024, 7, 1), basis=coupon) == 5


def test_independent_periods_allow_gaps_but_never_overlap():
    first = dc.AccrualPeriod(START, CHANGE, 360, 1, 360)
    later = replace(first, start=CHANGE + timedelta(days=1), end=END)
    assert dc.multi_period_accrual([first, later]) == 44
    with pytest.raises(ValueError, match="contiguous"):
        dc.piecewise_accrual([first, later])
    with pytest.raises(ValueError, match="overlapping"):
        dc.multi_period_accrual([first, first])
    with pytest.raises(ValueError, match="beyond"):
        dc.piecewise_accrual([first], end=END)


@pytest.mark.parametrize("invalid", [True, float("nan"), Decimal("Infinity"), "0.05"])
def test_reject_invalid_rates(invalid):
    with pytest.raises((TypeError, ValueError)):
        dc.accrued_interest(100, invalid, START, CHANGE, basis=360)


def test_invalid_periods_and_bases():
    with pytest.raises(ValueError):
        dc.accrual_fraction(CHANGE, START, 360)
    with pytest.raises(ValueError):
        dc.accrual_fraction(START, CHANGE, 0)
    with pytest.raises(ValueError):
        dc.accrual_fraction(START, CHANGE, lambda a, b: -1)
    with pytest.raises(ValueError):
        dc.AccrualPeriod(START, START, 100, 1, 365)
