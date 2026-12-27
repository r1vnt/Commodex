"""Swap schedules: periods, stubs, payment and notice dates, boundaries, alignment (section 7)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest

from commodex.instruments.base.references import BenchmarkReference
from commodex.instruments.cashflows.schedules.payment_lags import PaymentLag
from commodex.instruments.observables.types import CommodityReference
from commodex.instruments.specifications.types import SpecificationReference
from commodex.instruments.swaps.base import SwapInstrument, SwapLeg
from commodex.instruments.swaps.exceptions import (
    InvalidSwapLegError,
    InvalidSwapScheduleError,
)
from commodex.instruments.swaps.legs.fixed import fixed_rule
from commodex.instruments.swaps.legs.floating import floating_rule
from commodex.instruments.swaps.schedules.alignment import align_legs, period_coverage
from commodex.instruments.swaps.schedules.payment import NoticeAnchor, NoticeRule
from commodex.instruments.swaps.schedules.periods import DayBoundary, SeasonCycle
from commodex.instruments.swaps.types import LegQuantityRule, LegSchedule

SPEC = SpecificationReference(specification_id="SYNTHETIC.SWAP")
GAS = CommodityReference(commodity_id="GAS")
POWER = CommodityReference(commodity_id="POWER")
HUB = BenchmarkReference(benchmark_id="SYN.HUB", currency="EUR", unit="MWh")
LAG = PaymentLag(offset=5)
DAILY_RATE = LegQuantityRule(kind="rate_based", unit="MWh", rate="100", rate_basis="calendar_days")


def leg(schedule, *, leg_id="FLOAT", rule=None, quantity=DAILY_RATE, commodity=GAS, payer="floating_payer",
        receiver="fixed_payer"):
    return SwapLeg(leg_id=leg_id, payer=payer, receiver=receiver, commodity=commodity,
                   price_rule=rule or floating_rule(currency="EUR", benchmarks=[HUB], averaging="arithmetic_mean"),
                   quantity_rule=quantity, schedule=schedule, payment_currency="EUR")


def fixed_leg(schedule, quantity=DAILY_RATE):
    return leg(schedule, leg_id="FIXED", rule=fixed_rule(currency="EUR", price="30"), quantity=quantity,
               payer="fixed_payer", receiver="floating_payer")


class TestPeriodDates:
    def test_each_date_is_kept_separately(self) -> None:
        lagged = floating_rule(currency="EUR", benchmarks=[HUB], averaging="arithmetic_mean", lag_months=1)
        schedule = LegSchedule(frequency="monthly", payment_lag=LAG,
                               notice=NoticeRule(business_days=2, anchor=NoticeAnchor.PERIOD_END))
        february = leg(schedule, rule=lagged).periods(date(2027, 1, 1), date(2027, 3, 31))[1]
        assert (february.calculation_start, february.calculation_end) == (date(2027, 2, 1), date(2027, 2, 28))
        assert (february.pricing_start, february.pricing_end) == (date(2027, 1, 1), date(2027, 1, 31))
        assert february.fixing_dates[0] == date(2027, 1, 1) and february.fixing_dates[-1] == date(2027, 1, 29)
        assert len(february.fixing_dates) == 21  # the January weekdays
        # The price is known at the end of January, but the volume runs to the end of February.
        assert february.determination_date == date(2027, 1, 31)
        assert february.notice_date == date(2027, 3, 2) and february.payment_date == date(2027, 3, 5)

    def test_payment_adjustment_never_moves_the_calculation_period(self) -> None:
        schedule = LegSchedule(frequency="monthly", payment_lag=PaymentLag(offset=0))
        january = leg(schedule).periods(date(2027, 1, 1), date(2027, 1, 31))[0]
        assert january.calculation_end == date(2027, 1, 31)  # a Sunday
        assert january.unadjusted_payment_date == date(2027, 1, 31) and january.payment_date == date(2027, 2, 1)
        assert january.quantity == D(3100)  # 31 calendar days

    def test_notice_after_payment_is_refused(self) -> None:
        schedule = LegSchedule(frequency="monthly", payment_lag=PaymentLag(offset=1),
                               notice=NoticeRule(business_days=5))
        with pytest.raises(InvalidSwapScheduleError):
            leg(schedule).periods(date(2027, 1, 1), date(2027, 1, 31))


class TestFrequenciesAndStubs:
    def test_seasons(self) -> None:
        seasons = SeasonCycle.summer_winter(summer_start_month=4, winter_start_month=10)
        periods = leg(LegSchedule(frequency=seasons, payment_lag=LAG)).periods(date(2027, 2, 1), date(2028, 3, 31))
        assert [(p.label, p.calculation_start, p.calculation_end, p.is_stub) for p in periods] == [
            ("winter", date(2027, 2, 1), date(2027, 3, 31), True),
            ("summer", date(2027, 4, 1), date(2027, 9, 30), False),
            ("winter", date(2027, 10, 1), date(2028, 3, 31), False),
        ]
        assert periods[0].stub_position == "front"

    def test_explicit_regular_dates_make_stubs(self) -> None:
        short = LegSchedule(frequency="monthly", payment_lag=LAG, first_regular_start=date(2027, 2, 1),
                            last_regular_end=date(2027, 4, 1))
        periods = leg(short).periods(date(2027, 1, 15), date(2027, 4, 10))
        assert [(p.calculation_start, p.calculation_end, p.stub_position) for p in periods] == [
            (date(2027, 1, 15), date(2027, 1, 31), "front"),
            (date(2027, 2, 1), date(2027, 2, 28), None),
            (date(2027, 3, 1), date(2027, 3, 31), None),
            (date(2027, 4, 1), date(2027, 4, 10), "back"),
        ]
        long = LegSchedule(frequency="monthly", payment_lag=LAG, first_regular_start=date(2027, 2, 1),
                           stub_rule="long_front")
        first = leg(long).periods(date(2027, 1, 15), date(2027, 3, 31))[0]
        assert (first.calculation_start, first.calculation_end, first.is_stub) == (
            date(2027, 1, 15), date(2027, 2, 28), True)

    def test_no_stub_rule_refuses_a_remainder(self) -> None:
        schedule = LegSchedule(frequency="monthly", payment_lag=LAG, stub_rule="none")
        assert len(leg(schedule).periods(date(2027, 1, 1), date(2027, 3, 31))) == 3
        with pytest.raises(InvalidSwapScheduleError):
            leg(schedule).periods(date(2027, 1, 15), date(2027, 3, 31))


class TestDeliveryBoundaries:
    def test_gas_day_window(self) -> None:
        boundary = DayBoundary.gas_day(start_hour=6, timezone="Europe/London")
        january = leg(LegSchedule(frequency="monthly", payment_lag=LAG, day_boundary=boundary)).periods(
            date(2027, 1, 1), date(2027, 1, 31))[0]
        zone = ZoneInfo("Europe/London")
        assert january.delivery_start == datetime(2027, 1, 1, 6, tzinfo=zone)
        assert january.delivery_end == datetime(2027, 2, 1, 6, tzinfo=zone)
        assert january.delivery_hours == D(744)

    def test_power_hours_follow_the_clock_change(self) -> None:
        megawatts = LegQuantityRule(kind="rate_based", unit="MWh", rate="10", rate_basis="hours")
        schedule = LegSchedule(frequency="monthly", payment_lag=LAG,
                               day_boundary=DayBoundary.power_day(timezone="Europe/Berlin"))
        periods = leg(schedule, quantity=megawatts, commodity=POWER).periods(date(2027, 3, 1), date(2027, 10, 31))
        march, october = periods[0], periods[-1]
        assert march.delivery_hours == D(743) and march.quantity == D(7430)  # one hour lost on 28 March
        assert october.delivery_hours == D(745) and october.quantity == D(7450)
        with pytest.raises(InvalidSwapLegError):  # a rate per hour with no boundary to count hours
            leg(LegSchedule(frequency="monthly", payment_lag=LAG), quantity=megawatts, commodity=POWER)


def swap(fixed_schedule, floating_schedule, termination=date(2027, 3, 31)):
    return SwapInstrument(instrument_id="ALN-1", specification=SPEC, trade_date=date(2026, 12, 1),
                          effective_date=date(2027, 1, 1), termination_date=termination,
                          legs=(fixed_leg(fixed_schedule), leg(floating_schedule)))


class TestAlignment:
    def test_quarterly_against_monthly(self) -> None:
        instrument = swap(LegSchedule(frequency="quarterly", payment_lag=LAG),
                          LegSchedule(frequency="monthly", payment_lag=LAG))
        report = align_legs(instrument)
        assert [len(g.members) for g in report.groups] == [1, 1, 2]
        assert not report.aligned and len(report.unshared) == 2
        assert report.groups[-1].legs == ("FIXED", "FLOAT")
        (quarter,) = period_coverage(instrument, "FIXED", "FLOAT")
        assert quarter.contained == ("FLOAT:000", "FLOAT:001", "FLOAT:002") and quarter.exact
        # Each leg still calculates alone: the quarter is 90 days, the months 31, 28 and 31.
        assert instrument.periods("FIXED")[0].quantity == D(9000)
        assert [p.quantity for p in instrument.periods("FLOAT")] == [D(3100), D(2800), D(3100)]

    def test_weeks_that_cross_a_month_end_are_reported_not_split(self) -> None:
        instrument = swap(LegSchedule(frequency="monthly", payment_lag=LAG),
                          LegSchedule(frequency="weekly", payment_lag=LAG), termination=date(2027, 2, 20))
        january = period_coverage(instrument, "FIXED", "FLOAT")[0]
        assert january.overlapping and not january.exact
        assert all(p.calculation_end >= p.calculation_start for p in instrument.periods("FLOAT"))
