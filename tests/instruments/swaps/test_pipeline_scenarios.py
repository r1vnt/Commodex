"""Section 23, end to end: every swap scenario resolved from a trade through ``resolve_swap``.

The component tests check each building block on its own. Here the same
contracts go through the full pipeline (terms, schedules, quantities,
features, pricing, leg amounts, netting, outputs) and the payments the
resolved trade makes are checked against the hand-calculated figures. All
data is synthetic; nothing touches the network.
"""

from __future__ import annotations

import sys
from calendar import monthrange
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal as D
from pathlib import Path

from commodex.instruments.base.references import BenchmarkReference
from commodex.instruments.base.types import PartyReference
from commodex.instruments.observables.types import CommodityReference
from commodex.instruments.swaps.base import SwapTrade
from commodex.instruments.swaps.context import SwapContext
from commodex.instruments.swaps.contracts.basis import basis_swap
from commodex.instruments.swaps.contracts.common import constant_quantity
from commodex.instruments.swaps.contracts.index import index_swap
from commodex.instruments.swaps.enums import (
    CommonPricing,
    PeriodFixingState,
)
from commodex.instruments.swaps.exposure.volume import QuantityBasis
from commodex.instruments.swaps.legs.base import LegInputs, evaluate_period
from commodex.instruments.swaps.lifecycle import (
    blend_and_extend,
    clear,
    novate,
    terminate_partially,
)
from commodex.instruments.swaps.lifecycle.amendments import PartlyFixedRule
from commodex.instruments.swaps.pricing.disruption import (
    BenchmarkCessation,
    PublishedFixing,
)
from commodex.instruments.swaps.pricing.futures_based import (
    FuturesPriceRule,
    pin_schedule,
)
from commodex.instruments.swaps.quantities.rates import EligibleHours
from commodex.instruments.swaps.quantities.schedules import amortising_quantity
from commodex.instruments.swaps.resolution import SwapResolutionInputs, resolve_swap
from commodex.instruments.swaps.schedules.periods import DayBoundary
from commodex.instruments.swaps.sectors import (
    BaseMetalSwap,
    CrushSwap,
    PowerSwap,
    QuotationalPeriodSwap,
    gas_basis_swap,
    oil_linked_gas_swap,
    shaped_power_swap,
    virtual_ppa,
)
from commodex.instruments.swaps.sectors.power import HourlyVolumes
from commodex.instruments.swaps.settlement.corrections import (
    PeriodCorrection,
    correct_period,
    supersede_cashflows,
)
from commodex.instruments.swaps.structures import (
    ProcessingComponent,
    calendar_spread_swap,
    crush_spread_swap,
)
from commodex.instruments.swaps.structures.processing import spark_spread_swap
from commodex.instruments.swaps.terms import SwapFxTerms, SwapSettlementTerms
from commodex.instruments.swaps.types import LegSchedule

sys.path.insert(0, str(Path(__file__).parent))
import test_contracts as tc
import test_lifecycle as tlc
import test_pricing as tp
import test_sectors as ts
import test_settlement as tst
import test_structures as tsr


def when(y: int, m: int, d: int, hour: int = 18) -> SwapContext:
    return SwapContext(as_of=datetime(y, m, d, hour, tzinfo=UTC))


def trade(s, trade_id: str = "T-E2E") -> SwapTrade:
    """A trade naming one synthetic party for each role on the swap's legs."""
    roles = sorted({str(r.value) for leg in s.legs for r in (leg.payer, leg.receiver)})
    return SwapTrade(trade_id=trade_id, instrument=s, executed_at=datetime(2026, 12, 1, 15, tzinfo=UTC),
                     parties={r: PartyReference(party_id=f"SYN.{r.upper()}") for r in roles})


def payments(resolved) -> list[tuple[date, str, str, D, str]]:
    return [(o.due_date, o.payer_id, o.receiver_id, o.amount, o.currency)
            for g in resolved.payable_groups for o in g.output_obligations]


def amounts(resolved) -> list[D]:
    return [p[3] for p in payments(resolved)]


def nothing_unresolved(resolved) -> None:
    assert not [p for p in resolved.periods if not p.resolved], [p.period_id for p in resolved.periods
                                                                 if not p.resolved]
    assert all(g.output_obligations or g.status.value == "resolved" for g in resolved.netting_groups)


# ------------------------------------------------------------------------------------- oil


class TestOil:
    def test_average_over_an_expiring_futures_contract(self) -> None:
        nearby = BenchmarkReference(benchmark_id="SYN.CL.NEARBY", currency="USD", unit="bbl", commodity_id="WTI")
        s = tst.swap(instrument_id="E2E-PIN", termination_date=date(2027, 1, 31), benchmark=nearby,
                     quantity="1000")
        rule = FuturesPriceRule(benchmark_id="SYN.CL.NEARBY", product_id="SYN.CL", selection="nearby",
                                last_trading_day="keep_expiring", settlement_calendar=tp.Calendar("SYN.VENUE"))
        chain = (tp.TestFuturesBased.FEB, tp.TestFuturesBased.MAR)
        schedule = pin_schedule(rule, date(2027, 1, 1), date(2027, 1, 31), chain)
        period_id = str(s.periods("FLOATING")[0].period_id)
        prices = {"SYN.CL.2027-02:daily_settlement": dict.fromkeys(tp.JANUARY, D(70)),
                  "SYN.CL.2027-03:daily_settlement": dict.fromkeys(tp.JANUARY, D(73))}
        inputs = SwapResolutionInputs(pinned={("FLOATING", period_id): schedule}, contract_prices=prices)
        resolved = resolve_swap(trade(s), when(2027, 2, 10), inputs)
        # 14 days on February (to its last trading day, 20 January) at 70, 7 on March at 73: average 71.
        assert resolved.period("FLOATING", period_id).average == D(71)
        assert payments(resolved) == [(date(2027, 2, 5), "SYN.FLOATING_PAYER", "SYN.FIXED_PAYER", D("1000.00"),
                                       "USD")]
        gap = {**prices, "SYN.CL.2027-03:daily_settlement": dict.fromkeys(tp.JANUARY[:-1], D(73))}
        short = resolve_swap(trade(s), when(2027, 2, 10), SwapResolutionInputs(
            pinned={("FLOATING", period_id): schedule}, contract_prices=gap))
        assert payments(short) == [] and "pinned_contract_price_missing" in [d.code for d in short.diagnostics]

    def test_crack_style_basis_with_different_holidays(self) -> None:
        def resolved(rule):
            s = basis_swap(instrument_id=f"E2E-CP-{rule}", **tp.DATES, termination_date=date(2027, 1, 31),
                           commodity=tp.BRENT, first_benchmark=tp.DATED, second_benchmark=tp.WTI, currency="USD",
                           schedule=tp.MONTHLY, quantity="1000", unit="bbl", common_pricing=rule)
            market = LegInputs(fixings={"SYN.DATED": {d: D(90) if d == date(2027, 1, 25) else D(80)
                                                      for d in tp.JANUARY},
                                        "SYN.WTI": dict.fromkeys(tp.JANUARY, D(77))},
                               benchmark_calendars={"SYN.DATED": tp.TestCommonPricing.A,
                                                    "SYN.WTI": tp.TestCommonPricing.B})
            return resolve_swap(trade(s), when(2027, 2, 15), SwapResolutionInputs(market=market))

        assert amounts(resolved("separate_pricing")) == [D("3500.00")]  # DATED averages 80.5 on its own days
        assert amounts(resolved("common_pricing")) == [D("3000.00")]  # 25 January is not a common day

    def test_quarterly_fixed_leg_against_monthly_floating_legs(self) -> None:
        fixed = tst.build_leg(leg_id="FIXED", payer="fixed_payer", receiver="floating_payer",
                              rule=tst.fixed_rule(currency="USD", price="70", unit="bbl"),
                              quantity_rule=constant_quantity("30000", "bbl"), schedule=tst.QUARTERLY,
                              currency="USD", commodity=tst.BRENT)
        floating = tst.build_leg(leg_id="FLOATING", payer="floating_payer", receiver="fixed_payer",
                                 rule=tst.floating_rule(currency="USD", benchmarks=[tst.DATED],
                                                        averaging="arithmetic_mean", unit="bbl"),
                                 quantity_rule=constant_quantity("10000", "bbl"), schedule=tst.MONTHLY,
                                 currency="USD", commodity=tst.BRENT)
        s = tst.build_swap(instrument_id="E2E-QM", **tst.DATES, termination_date=date(2027, 3, 31),
                           legs=(fixed, floating), options={})
        resolved = resolve_swap(trade(s), when(2027, 4, 30), SwapResolutionInputs(
            market=tst.fixings({1: "78", 2: "66", 3: "71"})))
        got = [(p[1], p[2], p[3]) for p in payments(resolved)]
        assert got == [("SYN.FLOATING_PAYER", "SYN.FIXED_PAYER", D("780000.00")),
                       ("SYN.FLOATING_PAYER", "SYN.FIXED_PAYER", D("660000.00")),
                       ("SYN.FIXED_PAYER", "SYN.FLOATING_PAYER", D("1390000.00"))]  # 2,100,000 less 710,000

    def test_amortising_producer_hedge(self) -> None:
        volumes = amortising_quantity(tst.MONTHLY, date(2027, 1, 1), date(2027, 4, 30), unit="bbl",
                                      initial="10000", step="-1000", floor="7500")
        s = tst.swap(instrument_id="E2E-AM", termination_date=date(2027, 4, 30), quantity=None, unit=None,
                     quantity_rule=volumes)
        resolved = resolve_swap(trade(s), when(2027, 5, 31), SwapResolutionInputs(
            market=tst.fixings({1: "80", 2: "80", 3: "80", 4: "80"})))
        assert amounts(resolved) == [D("100000.00"), D("90000.00"), D("80000.00"), D("75000.00")]


# ------------------------------------------------------------------------------------- gas and LNG


class TestGas:
    def test_gas_basis_swap_fixes_its_legs_on_different_dates(self) -> None:
        basis = gas_basis_swap(instrument_id="E2E-GB", **{**ts.DATES, "effective_date": date(2027, 2, 1)},
                               termination_date=date(2027, 2, 28), commodity=ts.NG, index_benchmark=ts.HUB,
                               futures_benchmark=ts.GAS, currency="USD", schedule=ts.MONTHLY,
                               quantity_rule=constant_quantity("10000", "MMBtu"), spread="0.10")
        market = LegInputs(fixings={"SYN.HUB": {date(2027, 2, 1): D("3.20")}, "SYN.GAS": {date(2027, 1, 29): D(3)}})
        resolved = resolve_swap(trade(basis.swap), when(2027, 3, 15), SwapResolutionInputs(market=market))
        gross = {p.leg_id: p.gross_amount for p in resolved.periods}
        assert gross == {"INDEX": D(32000), "FUTURES": D(31000)}
        assert amounts(resolved) == [D("1000.00")]

    def test_oil_linked_lng_swap_with_a_lagged_average(self) -> None:
        linked = oil_linked_gas_swap(instrument_id="E2E-OL", **{**ts.DATES, "effective_date": date(2027, 4, 1)},
                                     termination_date=date(2027, 6, 30), commodity=ts.NG, oil_benchmark=ts.BRENT,
                                     lag="6-1-3", slope="0.14", constant="0.5", currency="USD",
                                     schedule=ts.MONTHLY, quantity_rule=constant_quantity("100000", "MMBtu"),
                                     fixed_price="11")
        brent = dict.fromkeys(tp.weekdays(date(2026, 9, 1), date(2027, 2, 28)), D(80))
        resolved = resolve_swap(trade(linked.swap), when(2027, 7, 31), SwapResolutionInputs(
            market=LegInputs(fixings={"SYN.BRENT": brent})))
        # One price holds for the quarter: 0.50 + 0.14 x 80 = 11.70 against 11.00 on 100,000 MMBtu a month.
        assert {p.average for p in resolved.leg_periods("FORMULA")} == {D("11.70")}
        assert amounts(resolved) == [D("70000.00")] * 3


# ------------------------------------------------------------------------------------- power


def _clock_change_swap(product: str, eligible: EligibleHours | None):
    london = DayBoundary.power_day(timezone="Europe/London")
    schedule = LegSchedule(frequency="daily", payment_lag=tst.MONTHLY.payment_lag, day_boundary=london)
    day = date(2027, 3, 28)  # clocks go forward: 23 hours
    s = tst.swap(instrument_id=f"E2E-{product}", **{**ts.ONE_DAY, "effective_date": day, "termination_date": day},
                 commodity=ts.POWER, benchmark=ts.PWR, schedule=schedule, quantity="1", unit="MWh")
    return PowerSwap(swap=s, product=product, eligible_hours=eligible), day, london


class TestPower:
    def test_base_and_peak_swaps_across_a_clock_change(self) -> None:
        for product, eligible, hours in (("base", None, 23), ("peak", EligibleHours(name="SYN peak",
                                                                                    hours=((8, 20),)), 12)):
            sector, day, london = _clock_change_swap(product, eligible)
            prices = {"SYN.PWR": {h: D(50) for h in ts.delivery_hours_for(day, london)}}
            resolved = resolve_swap(sector, when(2027, 4, 15), SwapResolutionInputs(
                trade=trade(sector.swap), hourly_prices=prices, hourly_volumes=HourlyVolumes(unit="MWh", rate="10")))
            floating = resolved.leg_periods("FLOATING")[0]
            assert floating.quantity == D(10 * hours) and floating.gross_amount == D(500 * hours)
            # Fixed 70 against floating 50 on the hours actually delivered.
            assert payments(resolved)[0][1:4] == ("SYN.FIXED_PAYER", "SYN.FLOATING_PAYER", D(200 * hours))
            assert "hourly_settlement" in [d.code for d in resolved.diagnostics]

    def test_shaped_power_swap_settles_hour_by_hour(self) -> None:
        day = date(2027, 1, 4)
        shaped = shaped_power_swap(instrument_id="E2E-SHAPE", **ts.ONE_DAY, commodity=ts.POWER, benchmark=ts.PWR,
                                   fixed_price="60", currency="USD", schedule=ts.DAILY_UTC,
                                   shape=HourlyVolumes(unit="MWh", by_hour=ts.split_day(day, 10, 30)))
        resolved = resolve_swap(shaped, when(2027, 1, 10), SwapResolutionInputs(
            trade=trade(shaped.swap), hourly_prices={"SYN.PWR": ts.split_day(day, 50, 100)}))
        # 12 x 10 x 50 + 12 x 30 x 100 = 42,000 against 480 MWh x 60 = 28,800.
        assert amounts(resolved) == [D("13200.00")]

    def test_virtual_ppa_on_metered_output(self) -> None:
        day = date(2027, 1, 4)
        vppa = virtual_ppa(instrument_id="E2E-VPPA", **ts.ONE_DAY, commodity=ts.POWER, reference=ts.PWR,
                           strike_price="30", currency="USD", schedule=ts.DAILY_UTC, production_key="SITE-1",
                           share="0.5", settlement_floor="0")
        prices = {"SYN.PWR": ts.split_day(day, -10, 40)}
        metered = HourlyVolumes(unit="MWh", by_hour={h: D(4) for h in ts.hours_of(day)})
        resolved = resolve_swap(vppa, when(2027, 1, 10), SwapResolutionInputs(
            trade=trade(vppa.swap), hourly_prices=prices, hourly_volumes=metered))
        # Half of 96 MWh = 48 MWh: reference 960 (morning floored at zero) against the strike's 1,440.
        assert amounts(resolved) == [D("480.00")]
        assert {p.quantity_basis for p in resolved.periods} == {QuantityBasis.ACTUAL}
        waiting = resolve_swap(vppa, when(2027, 1, 10), SwapResolutionInputs(trade=trade(vppa.swap),
                                                                              hourly_prices=prices))
        assert payments(waiting) == [] and any(r.kind.value == "volume" for r in waiting.unresolved_requirements)

    def test_spark_spread_with_different_leg_quantities(self) -> None:
        s = spark_spread_swap(instrument_id="E2E-SPARK", **tsr.JAN, power=tsr.POWER, gas=tsr.GAS, heat_rate="8.0",
                              power_quantity=constant_quantity("1000", "MWh"), fixed_spread="15",
                              common_pricing=CommonPricing.APPLIES)
        resolved = resolve_swap(trade(s), when(2027, 2, 15), SwapResolutionInputs(
            market=tsr.series(SYN_POWER={1: "60"}, SYN_GAS={1: "5"})))
        assert resolved.leg_periods("GAS")[0].quantity == D(8000)
        assert amounts(resolved) == [D("5000.00")]  # 60,000 - 40,000 - 15,000


# ------------------------------------------------------------------------------------- metals and agriculture


class TestMetalsAndAgriculture:
    CU = BenchmarkReference(benchmark_id="SYN.CU", currency="USD", unit="t", commodity_id="CU")

    def test_copper_average_swap(self) -> None:
        copper = BaseMetalSwap(swap=tst.swap(instrument_id="E2E-CU", benchmark=self.CU, unit="t", quantity="25",
                                             fixed_price="9500"), price_side="offer", official_price="SYN.CU")
        market = LegInputs(fixings={"SYN.CU": {d: D(p) for m, p in ((1, 9600), (2, 9400), (3, 9500))
                                               for d in tst.month(m)}})
        resolved = resolve_swap(copper, when(2027, 4, 30), SwapResolutionInputs(trade=trade(copper.swap),
                                                                                 market=market))
        assert [(p[1], p[3]) for p in payments(resolved)] == [("SYN.FLOATING_PAYER", D("2500.00")),
                                                               ("SYN.FIXED_PAYER", D("2500.00"))]
        assert len(resolved.netting_groups) == 3  # March nets to zero: no payment

    def test_quotational_period_swap(self) -> None:
        qp = calendar_spread_swap(instrument_id="E2E-QP", **tst.DATES, termination_date=date(2027, 3, 31),
                                  commodity=CommodityReference(commodity_id="CU"), benchmark=self.CU, currency="USD",
                                  schedule=tst.MONTHLY, offset_months=2, quantity="100", unit="t")
        sector = QuotationalPeriodSwap(swap=qp, months_apart=2)
        # The EARLIER leg prices two months before each period: November 2026 to March 2027, rising 100 a month.
        months = [(2026, 11), (2026, 12), (2027, 1), (2027, 2), (2027, 3)]
        market = LegInputs(fixings={"SYN.CU": {d: D(8800 + 100 * i) for i, (y, m) in enumerate(months)
                                               for d in tp.weekdays(date(y, m, 1), date(y, m, monthrange(y, m)[1]))}})
        resolved = resolve_swap(sector, when(2027, 6, 30), SwapResolutionInputs(trade=trade(qp), market=market))
        assert amounts(resolved) == [D("20000.00")] * 3  # 100 t x (the month less two months before)

    def test_soybean_crush_swap(self) -> None:
        crush = crush_spread_swap(
            instrument_id="E2E-CRUSH", **tst.DATES, termination_date=date(2027, 1, 31), schedule=tst.MONTHLY,
            currency="USD", soybeans=BenchmarkReference(benchmark_id="SYN.SOY", currency="USD", commodity_id="SOY"),
            soybean_quantity=constant_quantity("5000", "bu"),
            meal=ProcessingComponent(leg_id="MEAL", benchmark=BenchmarkReference(benchmark_id="SYN.MEAL",
                                                                                 commodity_id="MEAL"),
                                     unit="short_ton", ratio="0.022"),
            oil=ProcessingComponent(leg_id="OIL", benchmark=BenchmarkReference(benchmark_id="SYN.OIL",
                                                                               commodity_id="SOYOIL"),
                                    unit="lb", ratio="11"),
            fixed_spread="1.20", common_pricing=CommonPricing.APPLIES)
        sector = CrushSwap(swap=crush, meal_yield="0.022", oil_yield="11")
        days = tst.month(1)
        market = LegInputs(fixings={"SYN.SOY": dict.fromkeys(days, D(12)), "SYN.MEAL": dict.fromkeys(days, D(400)),
                                    "SYN.OIL": dict.fromkeys(days, D("0.60"))})
        resolved = resolve_swap(sector, when(2027, 2, 15), SwapResolutionInputs(trade=trade(crush), market=market))
        gross = {p.leg_id: p.gross_amount for p in resolved.periods}
        # 110 short tons of meal at 400 and 55,000 lb of oil at 0.60 against 5,000 bu at 12 and the 1.20 spread.
        assert (gross["MEAL"], gross["OIL"], gross["SOYBEANS"]) == (D(44000), D(33000), D(60000))
        assert amounts(resolved) == [D("11000.00")]


# ------------------------------------------------------------------------------------- index, currency


class TestIndexAndCurrency:
    def test_index_excess_and_total_return_swaps(self) -> None:
        common = {**tc.DATES, "termination_date": date(2027, 3, 31), "currency": "USD", "schedule": tc.QUARTERLY,
                  "commodity": CommodityReference(commodity_id="SYN.ENERGY.INDEX"), "index": tc.INDEX,
                  "initial_level": "100", "notional": "1000000"}
        level = {"SYN.INDEX": {date(2027, 3, 31): D(103)}}
        excess = index_swap(instrument_id="E2E-IDX-ER", **common, fee_rate="0.004")
        resolved = resolve_swap(trade(excess), when(2027, 4, 30), SwapResolutionInputs(
            market=LegInputs(fixings=level)))
        assert amounts(resolved) == [D("29000.00")]  # 3% return less 0.40% x 90/360
        total = index_swap(instrument_id="E2E-IDX-TR", **common, return_type="total", financing_benchmark=tc.SOFR,
                           spread="0.001")
        resolved = resolve_swap(trade(total), when(2027, 4, 30), SwapResolutionInputs(market=LegInputs(
            fixings={**level, "SYN.SOFR": {date(2027, 1, 1): D("0.0475")}})))
        # 30,000 return less financing at 4.85% on 1,000,000 for 90/360 = 12,125.
        assert amounts(resolved) == [D("17875.00")]

    def test_quanto_swap_pays_each_currency_gross(self) -> None:
        s = tst.eur_floating_swap()
        resolved = resolve_swap(trade(s), when(2027, 2, 15), SwapResolutionInputs(market=tst.fixings({1: "78"})))
        jan = [(p[3], p[4]) for p in payments(resolved) if p[0] <= date(2027, 2, 28)]
        assert sorted(jan) == [(D("624000.00"), "EUR"), (D("700000.00"), "USD")]  # 780,000 USD / 1.25: not netted

    def test_daily_fx_conversion_against_conversion_of_the_average(self) -> None:
        days = tp.JANUARY[:2]

        def resolved(application: str):
            fx = SwapFxTerms(kind="floating_fixing", base="EUR", quote="USD", fixing_source="SYN.FX",
                             fixing_offset_days=0, application=application)
            fixed = tst.build_leg(leg_id="FIXED", payer="fixed_payer", receiver="floating_payer",
                                  rule=tst.fixed_rule(currency="EUR", price="50", unit="bbl"),
                                  quantity_rule=constant_quantity("1000", "bbl"), schedule=tst.MONTHLY,
                                  currency="EUR", commodity=tst.BRENT)
            floating = tst.build_leg(leg_id="FLOATING", payer="floating_payer", receiver="fixed_payer",
                                     rule=tst.floating_rule(currency="USD", benchmarks=[tst.DATED],
                                                            averaging="arithmetic_mean", unit="bbl"),
                                     quantity_rule=constant_quantity("1000", "bbl"), schedule=tst.MONTHLY,
                                     currency="EUR", commodity=tst.BRENT)
            s = tst.build_swap(instrument_id=f"E2E-FX-{application}", **tst.DATES,
                               termination_date=date(2027, 1, 31), legs=(fixed, floating),
                               options={"settlement_terms": SwapSettlementTerms(fx=fx)})
            pay_day = s.periods("FLOATING")[0].payment_date
            market = LegInputs(fixings={"SYN.DATED": {days[0]: D(60), days[1]: D(100)}},
                               fx_rates={"EUR/USD": {days[0]: D("1.0"), days[1]: D("1.25"), pay_day: D("1.25"),
                                                     date(2027, 2, 3): D("1.25")}},
                               fixing_calendar=tp.Calendar("SYN.TWO", holidays=set(tp.JANUARY[2:])))
            return resolve_swap(trade(s), when(2027, 2, 15), SwapResolutionInputs(market=market))

        on_period, on_days = resolved("period_average"), resolved("daily_fixing")
        assert on_period.leg_periods("FLOATING")[0].gross_amount == D("64000.00")  # average 80 USD / 1.25
        assert on_days.leg_periods("FLOATING")[0].gross_amount == D("70000.00")  # (60 / 1.0 + 100 / 1.25) / 2
        assert amounts(on_period) == [D("14000.00")] and amounts(on_days) == [D("20000.00")]


# ------------------------------------------------------------------------------------- lifecycle


class TestLifecycle:
    def test_benchmark_corrected_after_payment(self) -> None:
        _, inputs, _, _, days = tst.TestCorrections().setup()  # 20 fixing days at 70 (one holiday)
        s = tst.swap(instrument_id="E2E-CORR", fixed_price="65",
                     settlement_terms=SwapSettlementTerms(correction_window_days=30))
        period = s.periods("FLOATING")[0]
        settled = evaluate_period(s.leg("FLOATING"), period, inputs)  # January pays 50,000 net to the receiver
        paid_on = settled.payment_date
        payment = [tst.PaymentRecord(payment_id="P-JAN", leg_id="FLOATING", period_id=period.period_id,
                                     amount=settled.amount, currency="USD", paid_on=paid_on)]
        due = resolve_swap(trade(s), when(paid_on.year, paid_on.month, paid_on.day - 1),
                           SwapResolutionInputs(market=inputs))  # the January payment as first instructed
        before = resolve_swap(trade(s), when(paid_on.year, paid_on.month, paid_on.day + 1),
                              SwapResolutionInputs(market=inputs, payments=payment))
        result = correct_period(s, PeriodCorrection(
            correction_id="C1", leg_id="FLOATING", period_id=period.period_id, prior_price=settled.price,
            revised_on=paid_on + timedelta(days=5), revised_fixings={"SYN.DATED": {days[3]: D(71)}}),
            settled=settled, inputs=inputs)
        revised = LegInputs(fixings={"SYN.DATED": {**inputs.fixings["SYN.DATED"], days[3]: D(71)}},
                            fixing_calendar=inputs.fixing_calendar)
        after = resolve_swap(trade(s), when(2027, 2, 20), SwapResolutionInputs(
            market=revised, payments=payment, corrections=[result]))
        old, new = before.period("FLOATING", str(period.period_id)), after.period("FLOATING", str(period.period_id))
        assert new.gross_amount - old.gross_amount == D("500.00")  # one day of 20 up $1 on 10,000 bbl
        assert new.fixing_state is PeriodFixingState.CORRECTED
        original = next(cf for cf in due.cashflows if cf.payment_date == settled.payment_date)
        cashflows, _ = supersede_cashflows([original], [result], cashflow_ids={
            ("FLOATING", str(period.period_id)): original.cashflow_id})
        adjustment = next(cf for cf in cashflows if cf.cashflow_id != original.cashflow_id)
        assert adjustment.amount.value == D("500.00")
        assert adjustment.metadata.revision.prior_cashflow_id == original.cashflow_id

    def test_benchmark_ended_during_the_trade(self) -> None:
        jan = tst.swap(instrument_id="E2E-CESS", termination_date=date(2027, 1, 31))
        days = tst.month(1)
        published = [PublishedFixing(benchmark_id="SYN.DATED" if d < days[10] else "SYN.NEW", day=d, value=D(70),
                                     published_at=datetime.combine(d, time(16), UTC),
                                     received_at=datetime.combine(d, time(17), UTC)) for d in days]
        cessation = BenchmarkCessation(benchmark_id="SYN.DATED", effective=days[10], replacement_id="SYN.NEW",
                                       spread="1.05", source="synthetic fallback protocol")
        resolved = resolve_swap(trade(jan), when(2027, 2, 10), SwapResolutionInputs(
            published=published, cessations=[cessation]))
        period = resolved.leg_periods("FLOATING")[0]
        assert period.resolved and len(period.fallbacks) == len(days) - 10
        assert period.average == (D(70) * 10 + D("71.05") * (len(days) - 10)) / len(days)
        without = resolve_swap(trade(jan), when(2027, 2, 10), SwapResolutionInputs(published=published))
        assert not without.leg_periods("FLOATING")[0].resolved  # the replacement applies only when supplied

    def test_benchmark_transition_for_unfixed_periods(self) -> None:
        h = tlc.history_for()
        h2 = tlc.transition_benchmark(h, tlc.statuses(h, tst.fixings({1: "78"}), as_of=date(2027, 2, 1)),
                                      leg_id="FLOATING", old_benchmark_id="SYN.DATED", new_benchmark=tlc.NEW,
                                      adjustment_spread="0.50", effective_date=date(2027, 2, 1),
                                      recorded_at=tlc.at(2, 1), amendment_id="BT-1", source="clause 7.2")
        resolved = resolve_swap(h2, when(2027, 3, 10), SwapResolutionInputs(
            market=tlc.both_benchmarks({1: "78", 2: "60"}, {1: "1", 2: "66"})))
        floating = [p.gross_amount for p in resolved.leg_periods("FLOATING")[:2]]
        assert floating == [D(780000), D(665000)]  # January on the old benchmark, February on the new + 0.50
        assert [(p[1], p[3]) for p in payments(resolved)] == [("CONSUMER", D("20000.00")),
                                                               ("CONSUMER", D("135000.00"))]

    def test_partial_termination_reduces_later_payments(self) -> None:
        h = tlc.history_for()
        out = terminate_partially(h, tlc.statuses(h, as_of=date(2026, 12, 15)), fraction="0.25",
                                  effective_date=date(2027, 7, 1), recorded_at=tlc.at(6, 28), amendment_id="PT-1",
                                  termination_amount=None)
        prices = {m: "78" for m in range(1, 8)}
        resolved = resolve_swap(out.history, when(2027, 8, 15), SwapResolutionInputs(
            market=LegInputs(fixings={"SYN.DATED": {d: D(prices[m]) for m in prices for d in tst.month(m)}})))
        assert amounts(resolved)[5:7] == [D("20000.00"), D("15000.00")]  # June on 10,000 bbl; July on 7,500

    def test_novation_moves_later_payments_to_the_new_party(self) -> None:
        h = tlc.history_for()
        st = tlc.statuses(h, tst.fixings({1: "78"}), as_of=date(2027, 2, 10),
                          payments=[tlc.pay(h, "FIXED", 0, "800000", date(2027, 2, 5))])
        h2, _ = novate(h, st, role="floating_payer", incoming=PartyReference(party_id="BANK-2"),
                       effective_date=date(2027, 3, 1), recorded_at=tlc.at(2, 20), novation_id="NOV-1",
                       consent_references=("CONSENT-77",))
        resolved = resolve_swap(h2, when(2027, 4, 15), SwapResolutionInputs(
            market=tst.fixings({1: "78", 2: "78", 3: "78"})))
        receivers = [p[2] for p in payments(resolved)]
        # A period stays with the outgoing party only if paid or due before 1 March: January stays; February
        # (due 5 March) and March move to the incoming party.
        assert receivers == ["BANK", "BANK-2", "BANK-2"]

    def test_blend_and_extend_prices_the_remaining_periods(self) -> None:
        h = tlc.history_for()
        st = tlc.statuses(h, tst.fixings({1: "78"}), as_of=date(2027, 2, 10),
                          payments=[tlc.pay(h, "FIXED", 0, "800000", date(2027, 2, 5))])
        h2 = blend_and_extend(h, st, fixed_leg_id="FIXED", blended_price="74.40",
                              new_termination_date=date(2028, 12, 31), effective_date=date(2027, 2, 1),
                              recorded_at=tlc.at(2, 10), amendment_id="BX-1", market_price="68",
                              partly_fixed=PartlyFixedRule.complete_on_old_terms())
        resolved = resolve_swap(h2, when(2027, 4, 15), SwapResolutionInputs(
            market=tst.fixings({1: "78", 2: "78", 3: "78"})))
        fixed = [p.gross_amount for p in resolved.leg_periods("FIXED")[:3]]
        assert fixed[0] == D(800000) and fixed[2] == D(744000)  # January untouched; March at the blended price
        assert len(resolved.leg_periods("FIXED")) == 24

    def test_cleared_swaps_settle_with_the_clearing_house(self) -> None:
        h = tlc.history_for()
        out = clear(h, tlc.statuses(h, as_of=date(2026, 12, 15)), clearing_house=tlc.CCP,
                    effective_date=date(2026, 12, 20), recorded_at=datetime(2026, 12, 20, tzinfo=UTC),
                    clearing_id="CLR-1")
        market = SwapResolutionInputs(market=tst.fixings({1: "78"}))
        sides = []
        for cleared in out.cleared:
            resolved = resolve_swap(cleared, when(2027, 2, 15), market)
            ((_, payer, receiver, amount, _),) = [p for p in payments(resolved) if p[0] <= date(2027, 2, 28)]
            sides.append({payer, receiver})
            assert amount == D("20000.00") and "CCP" in {payer, receiver}
        assert sides == [{"CONSUMER", "CCP"}, {"BANK", "CCP"}]


# ------------------------------------------------------------------------------------- physical


class TestPhysicalExchange:
    @staticmethod
    def exchange():
        from commodex.instruments.swaps.contracts.physical_exchange import (
            PhysicalExchange,
        )

        gold = CommodityReference(commodity_id="GOLD")
        vault = {"commodity": gold, "quantity": "1000", "unit": "ozt", "location": "SYN.VAULT",
                 "grade": "SYN.GOOD_DELIVERY", "price_currency": "USD"}
        near = tc.commitment("SPOT", "seller", "buyer", delivery_start=date(2027, 1, 12),
                             delivery_end=date(2027, 1, 12), price="2000.00", **vault)
        far = tc.commitment("FORWARD", "buyer", "seller", delivery_start=date(2027, 7, 12),
                            delivery_end=date(2027, 7, 12), price="2045.50", **vault)
        return PhysicalExchange(exchange_id="E2E-SF", kind="spot_forward", specification=tc.SPEC,
                                trade_date=date(2027, 1, 10), first=near, second=far)

    @staticmethod
    def record(obligation, day, *, quantity=None, amount=None, received=None):
        from commodex.instruments.swaps.resolution.physical import ExchangeRecord

        return ExchangeRecord(record_id=f"R-{obligation}-{day}", obligation_id=f"E2E-SF:{obligation}",
                              settled_on=day, received_at=received or datetime.combine(day, time(18), UTC),
                              quantity=quantity, amount=amount)

    def test_precious_metal_spot_forward_exchange_resolves_by_its_obligations(self) -> None:
        from commodex.instruments.swaps.contracts.physical_exchange import (
            ObligationKind,
        )
        from commodex.instruments.swaps.enums import ContractState
        from commodex.instruments.swaps.resolution.physical import (
            ExchangeObligationState as S,
        )

        parties = {"seller": PartyReference(party_id="SYN.BANK"), "buyer": PartyReference(party_id="SYN.CLIENT")}
        near_done = [self.record("SPOT:delivery", date(2027, 1, 12), quantity="1000"),
                     self.record("SPOT:payment", date(2027, 1, 12), amount="2000000.00")]

        def resolve(day, records=()):
            return resolve_swap(self.exchange(), when(*day), SwapResolutionInputs(exchange_records=records,
                                                                                  parties=parties))

        before = resolve((2027, 1, 11))
        assert {o.state for o in before.obligations} == {S.SCHEDULED}
        assert before.contract_state is ContractState.ACTIVE
        mid = resolve((2027, 2, 1), near_done)
        assert [(o.obligation_id.split(":", 1)[1], o.state) for o in mid.obligations] == [
            ("SPOT:delivery", S.MET), ("SPOT:payment", S.MET),
            ("FORWARD:delivery", S.SCHEDULED), ("FORWARD:payment", S.SCHEDULED)]
        (forward_payment,) = [o for o in mid.of(ObligationKind.PAYMENT) if "FORWARD" in o.obligation_id]
        assert (forward_payment.obligor_id, forward_payment.beneficiary_id, forward_payment.owed) == (
            "SYN.BANK", "SYN.CLIENT", D("2045500.00"))  # the seller buys the metal back at the forward price
        part = resolve((2027, 7, 12), [*near_done, self.record("FORWARD:delivery", date(2027, 7, 12),
                                                               quantity="400")])
        delivery = next(o for o in part.obligations if o.obligation_id == "E2E-SF:FORWARD:delivery")
        assert (delivery.state, delivery.outstanding) == (S.PARTLY_MET, D(600))
        late = resolve((2027, 7, 20), near_done)
        assert "exchange_obligation_overdue" in [d.code for d in late.diagnostics]
        done = [*near_done, self.record("FORWARD:delivery", date(2027, 7, 12), quantity="1000"),
                self.record("FORWARD:payment", date(2027, 7, 12), amount="2045500.00")]
        assert resolve((2027, 7, 20), done).contract_state is ContractState.COMPLETED
        # Records learnt after the cutoff change nothing; a record for more than is owed is refused.
        assert resolve((2027, 1, 12, 17), near_done).obligations[0].state is S.DUE
        over = resolve((2027, 2, 1), [*near_done, self.record("SPOT:delivery", date(2027, 1, 13), quantity="5")])
        assert "exchange_record_exceeds_obligation" in [d.code for d in over.diagnostics]
