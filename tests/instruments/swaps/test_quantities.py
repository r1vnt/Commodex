"""Swap volumes: rates, schedules, seasons, production, notionals and amendments (section 8)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest

from commodex.instruments.base.references import BenchmarkReference
from commodex.instruments.cashflows.schedules.payment_lags import PaymentLag
from commodex.instruments.observables.types import CommodityReference
from commodex.instruments.specifications.types import SpecificationReference
from commodex.instruments.swaps.base import SwapInstrument, SwapLeg
from commodex.instruments.swaps.contracts.fixed_floating import (
    floating_receiver_settlements,
)
from commodex.instruments.swaps.contracts.production_linked import (
    production_linked_swap,
)
from commodex.instruments.swaps.enums import AmountStatus
from commodex.instruments.swaps.exceptions import (
    InvalidSwapLegError,
    InvalidSwapQuantityError,
)
from commodex.instruments.swaps.legs.base import LegInputs
from commodex.instruments.swaps.legs.financing import financing_rule
from commodex.instruments.swaps.legs.fixed import fixed_rule
from commodex.instruments.swaps.legs.floating import floating_rule
from commodex.instruments.swaps.quantities.amendments import (
    QuantityAmendment,
    QuantityHistory,
)
from commodex.instruments.swaps.quantities.production import (
    ProductionReport,
    production_volumes,
)
from commodex.instruments.swaps.quantities.rates import EligibleHours
from commodex.instruments.swaps.quantities.schedules import (
    amortising_quantity,
    per_period_quantity,
    seasonal_quantity,
)
from commodex.instruments.swaps.schedules.periods import DayBoundary, SeasonCycle
from commodex.instruments.swaps.types import LegQuantityRule, LegSchedule

SPEC = SpecificationReference(specification_id="SYNTHETIC.SWAP")
GAS = CommodityReference(commodity_id="GAS")
CRUDE = CommodityReference(commodity_id="CRUDE")
HUB = BenchmarkReference(benchmark_id="SYN.HUB", currency="USD", unit="MMBtu")
DATED = BenchmarkReference(benchmark_id="SYN.DATED", currency="USD", unit="bbl")
GASOLINE = BenchmarkReference(benchmark_id="SYN.RBOB", currency="USD", unit="gal")
SOFR = BenchmarkReference(benchmark_id="SYN.SOFR", currency="USD")
MONTHLY = LegSchedule(frequency="monthly", payment_lag=PaymentLag(offset=5))


def leg(quantity_rule, *, schedule=MONTHLY, leg_id="L", commodity=GAS, rule=None):
    return SwapLeg(leg_id=leg_id, payer="payer", receiver="receiver", commodity=commodity,
                   price_rule=rule or fixed_rule(currency="USD", price="3"), quantity_rule=quantity_rule,
                   schedule=schedule, payment_currency="USD")


class TestRates:
    def test_a_leap_year_changes_the_total_not_the_rate(self) -> None:
        daily = LegQuantityRule(kind="rate_based", unit="MMBtu", rate="5000", rate_basis="calendar_days")
        feb_2027 = leg(daily).periods(date(2027, 2, 1), date(2027, 2, 28))[0]
        feb_2028 = leg(daily).periods(date(2028, 2, 1), date(2028, 2, 29))[0]
        assert (feb_2027.quantity, feb_2027.rate_count) == (D(140000), D(28))
        assert (feb_2028.quantity, feb_2028.rate_count) == (D(145000), D(29))
        assert feb_2027.quantity_rate == feb_2028.quantity_rate == D(5000)

    def test_hourly_rate_on_eligible_hours(self) -> None:
        peak = EligibleHours(name="SYN.PEAK", hours=((8, 20),), weekdays=frozenset(range(5)))
        megawatts = LegQuantityRule(kind="rate_based", unit="MWh", rate="25", rate_basis="hours",
                                    eligible_hours=peak)
        schedule = LegSchedule(frequency="monthly", payment_lag=PaymentLag(offset=5),
                               day_boundary=DayBoundary.power_day(timezone="Europe/Berlin"))
        march = leg(megawatts, schedule=schedule).periods(date(2027, 3, 1), date(2027, 3, 31))[0]
        assert march.rate_count == D(23 * 12)  # 23 weekdays x 12 peak hours; the clock change is off-peak
        assert march.quantity == D(6900) and march.quantity_rate == D(25)
        with pytest.raises(InvalidSwapQuantityError):  # eligible hours only narrow an hourly rate
            LegQuantityRule(kind="rate_based", unit="MWh", rate="25", rate_basis="calendar_days",
                            eligible_hours=peak)


class TestScheduledVolumes:
    def test_per_period_and_amortising(self) -> None:
        start, end = date(2027, 1, 1), date(2027, 4, 30)
        stated = per_period_quantity(MONTHLY, start, end, unit="bbl",
                                     values={date(2027, m, 1): str(1000 * m) for m in range(1, 5)})
        assert [p.quantity for p in leg(stated).periods(start, end)] == [D(1000), D(2000), D(3000), D(4000)]
        stepped = amortising_quantity(MONTHLY, start, end, unit="bbl", initial="10000", step="-1000", floor="7500")
        assert [v.quantity for v in stepped.schedule] == [D(10000), D(9000), D(8000), D(7500)]
        declining = amortising_quantity(MONTHLY, start, end, unit="bbl", initial="10000", percent="-0.1", places=0)
        assert [v.quantity for v in declining.schedule] == [D(10000), D(9000), D(8100), D(7290)]
        growing = amortising_quantity(MONTHLY, start, end, unit="bbl", initial="1000", step="500")
        assert growing.schedule[-1].quantity == D(2500)
        with pytest.raises(InvalidSwapQuantityError):
            amortising_quantity(MONTHLY, start, end, unit="bbl", initial="1000", step="1", percent="0.1")

    def test_seasonal_rates_follow_each_period_s_days(self) -> None:
        seasons = SeasonCycle.summer_winter(summer_start_month=4, winter_start_month=10)
        schedule = LegSchedule(frequency=seasons, payment_lag=PaymentLag(offset=5))
        start, end = date(2027, 4, 1), date(2028, 3, 31)
        rule = seasonal_quantity(schedule, start, end, unit="MMBtu", by_season={"summer": "5000", "winter": "10000"},
                                 rate_basis="calendar_days")
        summer, winter = leg(rule, schedule=schedule).periods(start, end)
        assert (summer.quantity, summer.quantity_rate) == (D(5000) * 183, D(5000))
        assert (winter.quantity, winter.quantity_rate) == (D(10000) * 183, D(10000))  # Oct 2027 to Mar 2028
        by_month = seasonal_quantity(MONTHLY, date(2027, 1, 1), date(2027, 2, 28), unit="MMBtu",
                                     by_month={1: "9000", 2: "8000"})
        assert [v.quantity for v in by_month.schedule] == [D(9000), D(8000)]
        quarterly = LegSchedule(frequency="quarterly", payment_lag=PaymentLag(offset=5))
        with pytest.raises(InvalidSwapQuantityError):  # a quarter never takes its first month's value
            seasonal_quantity(quarterly, date(2027, 1, 1), date(2027, 3, 31), unit="MMBtu", by_month={1: "9000"})


def report(revision, quantity, *, kind="actual", hours=0, unit="bbl", start=date(2027, 1, 1),
           end=date(2027, 1, 31), report_id=None):
    return ProductionReport(report_id=report_id or f"R{revision}{kind}", production_key="SYN.FIELD",
                            period_start=start, period_end=end, quantity=quantity, unit=unit, kind=kind,
                            revision=revision,
                            reported_at=datetime(2027, 2, 3, tzinfo=UTC) + timedelta(hours=hours))


class TestProduction:
    def test_latest_actual_report_at_the_cutoff(self) -> None:
        reports = [report(0, "8000"), report(1, "8200", hours=24), report(0, "9000", kind="forecast"),
                   report(2, "8300", hours=72)]
        result = production_volumes(reports, unit="bbl", as_of=datetime(2027, 2, 5, tzinfo=UTC))
        assert result.volumes == {"SYN.FIELD@2027-01-01/2027-01-31": D(8200)}
        assert [r.revision for r in result.superseded] == [0]
        assert [r.kind.value for r in result.not_actual] == ["forecast"]
        assert [r.revision for r in result.after_cutoff] == [2]
        with pytest.raises(InvalidSwapQuantityError):
            production_volumes([report(0, "1", unit="m3")], unit="bbl")
        with pytest.raises(InvalidSwapQuantityError):
            production_volumes([report(0, "1"), report(0, "2", report_id="DUP")], unit="bbl")

    def test_a_forecast_never_resolves_a_period(self) -> None:
        swap = production_linked_swap(instrument_id="PRD-1", specification=SPEC, trade_date=date(2026, 12, 1),
                                      effective_date=date(2027, 1, 1), termination_date=date(2027, 1, 31),
                                      commodity=CRUDE, benchmark=DATED, fixed_price="70", currency="USD",
                                      schedule=MONTHLY, production_key="SYN.FIELD", unit="bbl")
        fixings = {"SYN.DATED": {date(2027, 1, d): D(72) for d in range(1, 32) if date(2027, 1, d).weekday() < 5}}
        forecast_only = production_volumes([report(0, "9000", kind="forecast")], unit="bbl")
        row = floating_receiver_settlements(swap, LegInputs(fixings=fixings, volumes=forecast_only.volumes))[0]
        assert row.status is AmountStatus.UNRESOLVED and row.net is None
        actual = production_volumes([report(0, "8000")], unit="bbl")
        row = floating_receiver_settlements(swap, LegInputs(fixings=fixings, volumes=actual.volumes))[0]
        assert row.net == D("16000.00")


class TestUnitsAndNotionals:
    def test_a_money_notional_has_no_physical_quantity(self) -> None:
        notional = LegQuantityRule(kind="notional", unit="USD", quantity="10000000")
        financing = SwapLeg(leg_id="FIN", payer="payer", receiver="receiver", commodity=None,
                            price_rule=financing_rule(currency="USD", benchmark=SOFR, day_count_convention="ACT/360"),
                            quantity_rule=notional, schedule=MONTHLY, payment_currency="USD")
        period = financing.periods(date(2027, 1, 1), date(2027, 1, 31))[0]
        assert period.notional and period.quantity == D(10000000) and period.physical_quantity is None
        with pytest.raises(InvalidSwapLegError):  # a commodity leg on a money amount
            leg(notional)
        with pytest.raises(InvalidSwapLegError):  # a financing leg on barrels
            SwapLeg(leg_id="FIN", payer="payer", receiver="receiver", commodity=None,
                    price_rule=financing_rule(currency="USD", rate="0.05", day_count_convention="ACT/360"),
                    quantity_rule=LegQuantityRule(kind="constant", unit="USD", quantity="1"), schedule=MONTHLY,
                    payment_currency="USD")
        with pytest.raises(InvalidSwapQuantityError):
            LegQuantityRule(kind="notional", unit="bbl", quantity="1")

    def test_each_leg_has_its_own_unit(self) -> None:
        crude = leg(LegQuantityRule(kind="constant", unit="bbl", quantity="1000"), leg_id="CRUDE", commodity=CRUDE,
                    rule=fixed_rule(currency="USD", price="70"))
        gasoline = SwapLeg(leg_id="GASOLINE", payer="receiver", receiver="payer", commodity=CRUDE,
                           price_rule=floating_rule(currency="USD", benchmarks=[GASOLINE], averaging="arithmetic_mean"),
                           quantity_rule=LegQuantityRule(kind="constant", unit="gal", quantity="42000"),
                           schedule=MONTHLY, payment_currency="USD")
        swap = SwapInstrument(instrument_id="CRK-1", specification=SPEC, trade_date=date(2026, 12, 1),
                              effective_date=date(2027, 1, 1), termination_date=date(2027, 1, 31),
                              legs=(crude, gasoline))
        assert {p.leg_id: p.quantity_unit for p in swap.periods()} == {"CRUDE": "bbl", "GASOLINE": "gal"}


class TestAmendments:
    def test_amendments_keep_earlier_periods_and_the_original(self) -> None:
        original = LegQuantityRule(kind="constant", unit="bbl", quantity="10000")
        history = QuantityHistory(original=original, amendments=(
            QuantityAmendment(amendment_id="A1", effective_from=date(2027, 3, 1), agreed_on=date(2027, 2, 10),
                              quantity="8000", reason="reduced reserve"),))
        start, end = date(2027, 1, 1), date(2027, 4, 30)
        assert history.rule_as_of(MONTHLY, start, end, on=date(2027, 2, 1)) is original
        amended = history.rule_as_of(MONTHLY, start, end, on=date(2027, 2, 15))
        assert [v.quantity for v in amended.schedule] == [D(10000), D(10000), D(8000), D(8000)]
        later = history.amend(QuantityAmendment(amendment_id="A2", effective_from=date(2027, 4, 1),
                                                agreed_on=date(2027, 3, 5), quantity="9000"))
        assert [v.quantity for v in later.rule_as_of(MONTHLY, start, end).schedule][-1] == D(9000)
        assert history.original is original and len(history.amendments) == 1

    def test_amendments_are_checked(self) -> None:
        daily = LegQuantityRule(kind="rate_based", unit="MMBtu", rate="5000", rate_basis="calendar_days")
        start, end = date(2027, 1, 1), date(2027, 3, 31)
        history = QuantityHistory(original=daily, amendments=(
            QuantityAmendment(amendment_id="A1", effective_from=date(2027, 2, 1), agreed_on=date(2027, 1, 20),
                              rate="4000"),))
        amended = history.rule_as_of(MONTHLY, start, end)
        assert [p.quantity for p in leg(amended).periods(start, end)] == [D(155000), D(112000), D(124000)]
        with pytest.raises(InvalidSwapQuantityError):  # a rate is amended by rate
            QuantityHistory(original=daily, amendments=(
                QuantityAmendment(amendment_id="A2", effective_from=date(2027, 2, 1), agreed_on=date(2027, 1, 20),
                                  quantity="1"),))
        with pytest.raises(InvalidSwapQuantityError):  # January is already settled
            QuantityHistory(original=daily, locked_through=date(2027, 2, 1), amendments=history.amendments)
        mid_month = QuantityHistory(original=daily, amendments=(
            QuantityAmendment(amendment_id="A3", effective_from=date(2027, 2, 15), agreed_on=date(2027, 1, 20),
                              rate="4000"),))
        with pytest.raises(InvalidSwapQuantityError):
            mid_month.rule_as_of(MONTHLY, start, end)
