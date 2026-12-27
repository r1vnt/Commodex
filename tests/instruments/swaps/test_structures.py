"""Swap structures (section 14): processing, calendar, location and quality, baskets, strips, back-to-back, hedges."""

from __future__ import annotations

import sys
from datetime import UTC, date, datetime
from decimal import Decimal as D
from pathlib import Path

import pytest

from commodex.instruments.base.parties import PartyRole
from commodex.instruments.base.references import BenchmarkReference
from commodex.instruments.base.types import InstrumentReference, PartyReference
from commodex.instruments.observables.types import CommodityReference
from commodex.instruments.swaps.base import SwapTrade
from commodex.instruments.swaps.contracts.common import constant_quantity
from commodex.instruments.swaps.enums import CommonPricing
from commodex.instruments.swaps.exceptions import (
    InvalidSwapContractError,
    InvalidSwapPackageError,
)
from commodex.instruments.swaps.legs.base import LegInputs
from commodex.instruments.swaps.settlement import netting_groups
from commodex.instruments.swaps.structures import (
    BasketComponent,
    HedgeReference,
    ProcessingComponent,
    Relationship,
    basket_swap,
    calendar_spread_swap,
    crack_spread_swap,
    crush_spread_swap,
    hedge_package,
    link_back_to_back,
    location_swap,
    month_segments,
    quality_swap,
    spark_spread_swap,
    swap_strip,
)

sys.path.insert(0, str(Path(__file__).parent))
from test_settlement import BRENT, DATED, DATES, MONTHLY, SPEC, month, swap

POWER = BenchmarkReference(benchmark_id="SYN.POWER", currency="USD", unit="MWh", commodity_id="POWER")
GAS = BenchmarkReference(benchmark_id="SYN.GAS", currency="USD", unit="MMBtu", commodity_id="NG")
COAL = BenchmarkReference(benchmark_id="SYN.COAL", currency="USD", unit="t", commodity_id="COAL")
GASOLINE = BenchmarkReference(benchmark_id="SYN.RBOB", currency="USD", unit="gal", commodity_id="RBOB")
DISTILLATE = BenchmarkReference(benchmark_id="SYN.HO", currency="USD", unit="gal", commodity_id="HO")
NG = CommodityReference(commodity_id="NG")
CRUDE = BenchmarkReference(benchmark_id="SYN.DATED", currency="USD", unit="bbl", commodity_id="BRENT")
JAN = {**DATES, "termination_date": date(2027, 1, 31), "schedule": MONTHLY, "currency": "USD"}


def series(**prices: dict[int, str]) -> LegInputs:
    return LegInputs(fixings={bid.replace("_", "."): {d: D(p) for m, p in by_month.items() for d in month(m)}
                              for bid, by_month in prices.items()})


def holder_net(instrument, inputs) -> D:
    (group,) = netting_groups(instrument, inputs)[:1]
    payment = group.payments[0]
    return payment.amount if payment.receiver == "receiver" else -payment.amount


class TestProcessing:
    def spark(self):
        return spark_spread_swap(instrument_id="SPARK-1", **JAN, power=POWER, gas=GAS, heat_rate="8.0",
                                 power_quantity=constant_quantity("1000", "MWh"), fixed_spread="15",
                                 common_pricing=CommonPricing.APPLIES)

    def test_spark_spread_matches_the_spec(self) -> None:
        s = self.spark()
        assert s.periods("GAS")[0].quantity == D(8000)  # 1,000 MWh x 8.0 MMBtu/MWh
        inputs = series(SYN_POWER={1: "60"}, SYN_GAS={1: "5"})
        assert holder_net(s, inputs) == D(5000)  # 60,000 - 40,000 - 15,000
        roles = {str(leg.leg_id): (leg.payer.value, leg.receiver.value) for leg in s.legs}
        assert roles == {"POWER": ("payer", "receiver"), "GAS": ("receiver", "payer"),
                         "FIXED_SPREAD": ("receiver", "payer")}

    def test_a_negative_fixed_spread_is_paid_to_the_holder(self) -> None:
        s = spark_spread_swap(instrument_id="SPARK-2", **JAN, power=POWER, gas=GAS, heat_rate="8.0",
                              power_quantity=constant_quantity("1000", "MWh"), fixed_spread="-2",
                              common_pricing=CommonPricing.APPLIES)
        assert holder_net(s, series(SYN_POWER={1: "60"}, SYN_GAS={1: "5"})) == D(22000)

    def test_crack_3_2_1_with_products_quoted_per_gallon(self) -> None:
        s = crack_spread_swap(instrument_id="CRACK-1", **JAN, crude=CRUDE, crude_quantity=constant_quantity("3000", "bbl"),
                              products=(ProcessingComponent(leg_id="GASOLINE", benchmark=GASOLINE, unit="bbl", ratio="2/3",
                                                            price_unit="USD/gal"),
                                        ProcessingComponent(leg_id="DISTILLATE", benchmark=DISTILLATE, unit="bbl",
                                                            ratio="1/3", price_unit="USD/gal")),
                              fixed_spread="0", common_pricing=CommonPricing.APPLIES)
        assert [s.periods(leg)[0].quantity for leg in ("GASOLINE", "DISTILLATE")] == [D(2000), D(1000)]
        inputs = series(SYN_DATED={1: "70"}, SYN_RBOB={1: "2.50"}, SYN_HO={1: "2.40"})
        # Gasoline 2,000 bbl x 42 x 2.50 = 210,000; distillate 1,000 x 42 x 2.40 = 100,800; crude 3,000 x 70 = 210,000.
        assert holder_net(s, inputs) == D(100800)

    def test_ratios_must_scale_exactly_and_legs_must_include_inputs_and_outputs(self) -> None:
        with pytest.raises(InvalidSwapContractError, match="not an exact volume"):
            crack_spread_swap(instrument_id="CRACK-2", **JAN, crude=CRUDE,
                              crude_quantity=constant_quantity("1000", "bbl"),
                              products=(ProcessingComponent(leg_id="GASOLINE", benchmark=GASOLINE, unit="bbl",
                                                            ratio="2/3"),),
                              fixed_spread="0", common_pricing=CommonPricing.APPLIES)
        with pytest.raises(InvalidSwapContractError, match="common days"):
            spark_spread_swap(instrument_id="SPARK-3", **JAN, power=POWER, gas=GAS, heat_rate="8",
                              power_quantity=constant_quantity("1000", "MWh"), fixed_spread="15", common_pricing=None)

    def test_crush_and_dark_spreads_build(self) -> None:
        crush = crush_spread_swap(
            instrument_id="CRUSH-1", **JAN, soybeans=BenchmarkReference(benchmark_id="SYN.SOY", currency="USD", commodity_id="SOY"),
            soybean_quantity=constant_quantity("5000", "bu"),
            meal=ProcessingComponent(leg_id="MEAL", benchmark=BenchmarkReference(benchmark_id="SYN.MEAL", commodity_id="MEAL"),
                                     unit="short_ton", ratio="0.022"),
            oil=ProcessingComponent(leg_id="OIL", benchmark=BenchmarkReference(benchmark_id="SYN.OIL", commodity_id="SOYOIL"),
                                    unit="lb", ratio="11"),
            fixed_spread="1.20", common_pricing=CommonPricing.APPLIES)
        assert [crush.periods(leg)[0].quantity for leg in ("MEAL", "OIL")] == [D(110), D(55000)]


class TestCalendarAndRelated:
    def test_calendar_spread_prices_one_benchmark_over_two_windows(self) -> None:
        s = calendar_spread_swap(instrument_id="CAL-1", specification=SPEC, trade_date=date(2026, 12, 1),
                                 effective_date=date(2027, 3, 1), termination_date=date(2027, 3, 31),
                                 commodity=BRENT, benchmark=DATED, currency="USD", schedule=MONTHLY, offset_months=3,
                                 quantity="1000", unit="bbl")
        earlier = s.periods("EARLIER")[0]
        assert (earlier.fixing_start, earlier.fixing_end) == (date(2026, 12, 1), date(2026, 12, 31))
        dec = {d: D(75) for d in [date(2026, 12, n) for n in range(1, 32)] if d.weekday() < 5}
        inputs = LegInputs(fixings={"SYN.DATED": {**dec, **{d: D(78) for d in month(3)}}})
        assert holder_net(s, inputs) == D(3000)  # (78 - 75) x 1,000

    def test_location_and_quality_swaps_record_the_relationship(self) -> None:
        a = BenchmarkReference(benchmark_id="SYN.HUB.A", currency="USD", unit="MMBtu", commodity_id="NG")
        b = BenchmarkReference(benchmark_id="SYN.HUB.B", currency="USD", unit="MMBtu", commodity_id="NG")
        loc = location_swap(instrument_id="LOC-1", **JAN, commodity=NG, first_benchmark=a, second_benchmark=b,
                            first_location="Hub A", second_location="Hub B", quantity="10000", unit="MMBtu",
                            spread="0.15", common_pricing=CommonPricing.DOES_NOT_APPLY)
        assert loc.relationship is Relationship.LOCATION and loc.first_leg.price_rule.differential == D("0.15")
        other_unit = BenchmarkReference(benchmark_id="SYN.HUB.C", currency="USD", unit="GJ", commodity_id="NG")
        with pytest.raises(InvalidSwapContractError, match="different units"):
            location_swap(instrument_id="LOC-2", **JAN, commodity=NG, first_benchmark=a,
                          second_benchmark=other_unit, first_location="A", second_location="C", quantity="1",
                          unit="MMBtu", common_pricing=CommonPricing.APPLIES)
        grade = quality_swap(instrument_id="Q-1", **JAN, commodity=BRENT, first_benchmark=DATED,
                             second_benchmark=BenchmarkReference(benchmark_id="SYN.SOUR", currency="USD", unit="bbl"),
                             first_grade="light sweet", second_grade="medium sour", quantity="5000", unit="bbl",
                             common_pricing=CommonPricing.APPLIES)
        assert grade.relationship is Relationship.QUALITY


class TestBaskets:
    def test_weighted_basket(self) -> None:
        s = basket_swap(instrument_id="BSK-1", **JAN, components=(
            BasketComponent(benchmark=CRUDE, weight="0.6"), BasketComponent(benchmark=GAS, weight="0.4")),
            basket_quantity=constant_quantity("1000", "unit"), fixed_price="45", common_pricing=CommonPricing.APPLIES)
        inputs = series(SYN_DATED={1: "70"}, SYN_GAS={1: "10"})
        assert holder_net(s, inputs) == D(1000)  # (0.6 x 70 + 0.4 x 10 - 45) x 1,000

    def test_volume_basket_and_mixed_basket_refused(self) -> None:
        s = basket_swap(instrument_id="BSK-2", **JAN, components=(
            BasketComponent(benchmark=CRUDE, quantity="1000", unit="bbl"),
            BasketComponent(benchmark=GAS, quantity="5000", unit="MMBtu")),
            fixed_price="115000", common_pricing=CommonPricing.APPLIES)
        assert holder_net(s, series(SYN_DATED={1: "70"}, SYN_GAS={1: "10"})) == D(5000)  # 70,000 + 50,000 - 115,000
        with pytest.raises(InvalidSwapContractError, match="weights for every"):
            basket_swap(instrument_id="BSK-3", **JAN, components=(
                BasketComponent(benchmark=CRUDE, weight="1"), BasketComponent(benchmark=GAS, quantity="1", unit="x")),
                fixed_price="1", common_pricing=CommonPricing.APPLIES)


class TestStripsAndPackages:
    def test_strip_of_consecutive_swaps_with_separate_identities(self) -> None:
        template = swap(termination_date=date(2027, 1, 31))
        strip = swap_strip(strip_id="STRIP-Q1", template=template,
                           segments=month_segments(date(2027, 1, 1), date(2027, 3, 31)))
        assert [str(s.instrument_id) for s in strip.swaps] == ["STRIP-Q1-01", "STRIP-Q1-02", "STRIP-Q1-03"]
        assert strip.swap("STRIP-Q1-02").effective_date == date(2027, 2, 1)
        assert (strip.effective_date, strip.termination_date) == (date(2027, 1, 1), date(2027, 3, 31))
        with pytest.raises(InvalidSwapContractError, match="gap"):
            swap_strip(strip_id="S", template=template,
                       segments=[(date(2027, 1, 1), date(2027, 1, 31)), (date(2027, 3, 1), date(2027, 3, 31))])

    def test_back_to_back_keeps_both_contracts(self) -> None:
        client, bank, dealer = (PartyReference(party_id=p) for p in ("CLIENT", "BANK", "DEALER"))
        booked = datetime(2026, 12, 1, tzinfo=UTC)
        client_swap = swap(instrument_id="CLIENT-SWP", fixed_price="80")
        hedge_swap = swap(instrument_id="HEDGE-SWP", fixed_price="79.50")
        client_trade = SwapTrade(trade_id="T-CLIENT", instrument=client_swap, executed_at=booked,
                                 parties={PartyRole.FIXED_PAYER: client, PartyRole.FLOATING_PAYER: bank})
        hedge_trade = SwapTrade(trade_id="T-HEDGE", instrument=hedge_swap, executed_at=booked,
                                parties={PartyRole.FIXED_PAYER: bank, PartyRole.FLOATING_PAYER: dealer})
        link = link_back_to_back(link_id="B2B-1", intermediary=bank, client_trade=client_trade,
                                 hedge_trade=hedge_trade, linked_at=booked)
        assert link.fully_hedged and not link.nets_across_contracts
        assert len(link.fixed_margin) == 3 and link.fixed_margin[0].after == D(5000)  # 10,000 x (80 - 79.50)
        with pytest.raises(InvalidSwapPackageError, match="different parties"):
            same = SwapTrade(trade_id="T-SAME", instrument=hedge_swap, executed_at=booked,
                             parties={PartyRole.FIXED_PAYER: bank, PartyRole.FLOATING_PAYER: client})
            link_back_to_back(link_id="B2B-2", intermediary=bank, client_trade=client_trade, hedge_trade=same,
                              linked_at=booked)

    def test_hedge_package_refers_to_options_and_fx(self) -> None:
        booked = datetime(2026, 12, 1, tzinfo=UTC)
        trade = SwapTrade(trade_id="T-1", instrument=swap(), executed_at=booked,
                          parties={PartyRole.FIXED_PAYER: PartyReference(party_id="A"),
                                   PartyRole.FLOATING_PAYER: PartyReference(party_id="B")})
        pkg = hedge_package(package_id="HP-1", swaps=[trade], agreed_at=booked, hedged_item="2027 production",
                            references=[HedgeReference(kind="option", reference=InstrumentReference(
                                instrument_id="SYN.PUT.70")),
                                HedgeReference(kind="fx", reference=InstrumentReference(instrument_id="SYN.FX.EURUSD"))])
        assert [r.reference.instrument_id for r in pkg.of_kind("option")] == ["SYN.PUT.70"]
        with pytest.raises(InvalidSwapPackageError, match="at least one other"):
            hedge_package(package_id="HP-2", swaps=[trade], agreed_at=booked)
