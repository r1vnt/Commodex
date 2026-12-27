"""Sector swaps (section 15): each sector wraps a generic swap and checks only its own rules."""

from __future__ import annotations

import sys
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path

import pytest

from commodex.instruments.base.references import BenchmarkReference
from commodex.instruments.base.support.physical import PhysicalFactor
from commodex.instruments.cashflows.schedules.payment_lags import PaymentLag
from commodex.instruments.observables.types import CommodityReference
from commodex.instruments.swaps.contracts.common import constant_quantity
from commodex.instruments.swaps.contracts.contracts_for_difference import (
    strike_price_contract,
)
from commodex.instruments.swaps.enums import AmountStatus, CommonPricing
from commodex.instruments.swaps.exceptions import (
    InvalidSwapContractError,
    InvalidSwapLegError,
)
from commodex.instruments.swaps.legs.base import LegInputs, evaluate_period
from commodex.instruments.swaps.pricing.lagged import LaggedAverage
from commodex.instruments.swaps.quantities.rates import EligibleHours
from commodex.instruments.swaps.schedules.periods import DayBoundary
from commodex.instruments.swaps.sectors import (
    AnnouncedPriceSwap,
    BaseMetalSwap,
    BatteryMetalSwap,
    CertificateSwap,
    ContentBasis,
    CrudeSwap,
    CrushSwap,
    DailyIndexSwap,
    FreightSwap,
    GasSwap,
    GrainSwap,
    HeatRateSwap,
    HourlyVolumes,
    IndustrialSwap,
    IronOreSwap,
    LpgSwap,
    OilLinkedGasSwap,
    PowerSwap,
    PreciousMetalSwap,
    ProductCrackSwap,
    QuotationalPeriodSwap,
    StrikePriceContract,
    clean_spread_swap,
    crop_year,
    delivery_hours,
    gas_basis_swap,
    oil_linked_gas_swap,
    shaped_power_swap,
    virtual_ppa,
)
from commodex.instruments.swaps.settlement import netting_groups
from commodex.instruments.swaps.structures import (
    ProcessingComponent,
    calendar_spread_swap,
    crack_spread_swap,
    crush_spread_swap,
    spark_spread_swap,
)
from commodex.instruments.swaps.types import LegSchedule

sys.path.insert(0, str(Path(__file__).parent))
from test_settlement import DATES, MONTHLY, SPEC, month, swap

POWER = CommodityReference(commodity_id="POWER")
NG = CommodityReference(commodity_id="NG")
PWR = BenchmarkReference(benchmark_id="SYN.PWR", currency="USD", unit="MWh", commodity_id="POWER")
GAS = BenchmarkReference(benchmark_id="SYN.GAS", currency="USD", unit="MMBtu", commodity_id="NG")
HUB = BenchmarkReference(benchmark_id="SYN.HUB", currency="USD", unit="MMBtu", commodity_id="NG")
BRENT = BenchmarkReference(benchmark_id="SYN.BRENT", currency="USD", unit="bbl", commodity_id="BRENT")
CARBON = BenchmarkReference(benchmark_id="SYN.EUA", currency="USD", unit="t", commodity_id="EUA")
UTC_DAY = DayBoundary.power_day(timezone="UTC")
DAILY_UTC = LegSchedule(frequency="daily", payment_lag=PaymentLag(offset=2), day_boundary=UTC_DAY)
ONE_DAY = {"specification": SPEC, "trade_date": date(2026, 12, 1), "effective_date": date(2027, 1, 4),
           "termination_date": date(2027, 1, 4)}


def hours_of(day: date, zone: str = "UTC"):
    return delivery_hours_for(day, DayBoundary.power_day(timezone=zone))


def delivery_hours_for(day: date, boundary: DayBoundary) -> list[datetime]:
    start, end = boundary.window(day, day)
    moment, out = start.astimezone(UTC), []
    while moment < end.astimezone(UTC):
        out.append(moment)
        moment += timedelta(hours=1)
    return out


def split_day(day: date, morning, afternoon) -> dict[datetime, D]:
    """Hours 0-11 at ``morning``, hours 12-23 at ``afternoon``."""
    return {h: D(str(morning if h.hour < 12 else afternoon)) for h in hours_of(day)}


def by_leg(amounts):
    return {str(a.leg_id): a for a in amounts}


# -- power -----------------------------------------------------------------------
class TestPower:
    def test_shaped_volume_is_settled_hour_by_hour_not_on_an_average(self) -> None:
        day = date(2027, 1, 4)
        shape = HourlyVolumes(unit="MWh", by_hour=split_day(day, 10, 30))
        shaped = shaped_power_swap(instrument_id="SHAPE-1", **ONE_DAY, commodity=POWER, benchmark=PWR,
                                   fixed_price="60", currency="USD", schedule=DAILY_UTC, shape=shape)
        assert shaped.swap.periods("FIXED")[0].quantity == D(480)
        amounts = by_leg(shaped.amounts({"SYN.PWR": split_day(day, 50, 100)}))
        # 12 x 10 x 50 + 12 x 30 x 100 = 42,000; the average price 75 x 480 MWh would wrongly give 36,000.
        assert amounts["FLOATING"].amount == D(42000)
        assert amounts["FIXED"].amount == D(28800)
        (group,) = netting_groups(shaped.swap, amounts=tuple(amounts.values()))
        assert group.payments[0].amount == D(13200)

    def test_a_missing_hour_leaves_the_period_unresolved(self) -> None:
        day = date(2027, 1, 4)
        shaped = shaped_power_swap(instrument_id="SHAPE-2", **ONE_DAY, commodity=POWER, benchmark=PWR,
                                   fixed_price="60", currency="USD", schedule=DAILY_UTC,
                                   shape=HourlyVolumes(unit="MWh", by_hour=split_day(day, 10, 30)))
        prices = split_day(day, 50, 100)
        prices.pop(next(iter(prices)))
        floating = by_leg(shaped.amounts({"SYN.PWR": prices}))["FLOATING"]
        assert floating.status is AmountStatus.UNRESOLVED and floating.amount is None
        assert len(floating.missing) == 1

    def test_clock_change_days_count_the_hours_actually_delivered(self) -> None:
        london = DayBoundary.power_day(timezone="Europe/London")
        schedule = LegSchedule(frequency="daily", payment_lag=PaymentLag(offset=2), day_boundary=london)
        day = date(2027, 3, 28)  # clocks go forward: 23 hours
        terms = {**ONE_DAY, "effective_date": day, "termination_date": day}
        base = PowerSwap(swap=swap(instrument_id="BASE-1", **terms, commodity=POWER, benchmark=PWR,
                                   schedule=schedule, quantity="1", unit="MWh"), product="base")
        prices = {"SYN.PWR": {h: D(50) for h in delivery_hours_for(day, london)}}
        floating = by_leg(base.amounts(prices, HourlyVolumes(unit="MWh", rate="10")))["FLOATING"]
        assert floating.quantity == D(230) and floating.amount == D(11500)
        peak = EligibleHours(name="SYN peak", hours=((8, 20),))
        leg = base.swap.leg("FLOATING")
        assert len(delivery_hours(leg, base.swap.periods("FLOATING")[0], peak)) == 12

    def test_peak_needs_the_markets_hours_and_every_leg_a_day_boundary(self) -> None:
        with pytest.raises(InvalidSwapContractError, match="eligible hours"):
            PowerSwap(swap=swap(instrument_id="PEAK-1", **ONE_DAY, commodity=POWER, benchmark=PWR,
                                schedule=DAILY_UTC, quantity="1", unit="MWh"), product="peak")
        with pytest.raises(InvalidSwapContractError, match="power-day boundary"):
            PowerSwap(swap=swap(instrument_id="BASE-2", **ONE_DAY, commodity=POWER, benchmark=PWR,
                                quantity="1", unit="MWh"), product="base")

    def strike(self, rule) -> StrikePriceContract:
        contract = strike_price_contract(instrument_id="CFD-1", **ONE_DAY, commodity=POWER, reference=PWR,
                                         strike_price="30", currency="USD", schedule=DAILY_UTC, unit="MWh",
                                         quantity="1")
        return StrikePriceContract(swap=contract, negative_rule=rule)

    @pytest.mark.parametrize(("rule", "floating", "fixed"), [
        ("pay_as_usual", 360, 720),  # 12 x -10 + 12 x 40 against 24 x 30
        ("no_payment_in_negative_hours", 480, 360),  # negative hours drop out of both legs
        ("reference_floored_at_zero", 480, 720),  # negative hours count at zero
    ])
    def test_negative_price_rules(self, rule, floating, fixed) -> None:
        contract = self.strike(rule)
        amounts = by_leg(contract.amounts({"SYN.PWR": split_day(date(2027, 1, 4), -10, 40)},
                                          HourlyVolumes(unit="MWh", rate="1")))
        assert (amounts["FLOATING"].amount, amounts["FIXED"].amount) == (D(floating), D(fixed))

    def test_virtual_ppa_uses_metered_output_its_share_and_its_floor(self) -> None:
        day = date(2027, 1, 4)
        vppa = virtual_ppa(instrument_id="VPPA-1", **ONE_DAY, commodity=POWER, reference=PWR, strike_price="30",
                           currency="USD", schedule=DAILY_UTC, production_key="SITE-1", share="0.5",
                           settlement_floor="0")
        metered = HourlyVolumes(unit="MWh", by_hour={h: D(4) for h in hours_of(day)})
        amounts = by_leg(vppa.amounts({"SYN.PWR": split_day(day, -10, 40)}, metered))
        # Half of 96 MWh = 48 MWh; morning reference floored at 0: 24 x 0 + 24 x 40 = 960.
        assert amounts["FLOATING"].quantity == D(48) and amounts["FLOATING"].amount == D(960)
        assert amounts["FIXED"].amount == D(1440)
        unmetered = by_leg(vppa.amounts({"SYN.PWR": split_day(day, -10, 40)},
                                        HourlyVolumes(unit="MWh", by_hour={hours_of(day)[0]: D(4)})))
        assert unmetered["FIXED"].status is AmountStatus.UNRESOLVED

    def test_heat_rate_swap_checks_gas_volume(self) -> None:
        spark = spark_spread_swap(instrument_id="HR-1", **DATES, termination_date=date(2027, 1, 31),
                                  schedule=MONTHLY, currency="USD", power=PWR, gas=GAS, heat_rate="8.0",
                                  power_quantity=constant_quantity("1000", "MWh"), fixed_spread="15",
                                  common_pricing=CommonPricing.APPLIES)
        assert HeatRateSwap(swap=spark, heat_rate="8.0").heat_rate == D(8)
        with pytest.raises(InvalidSwapContractError, match="heat rate"):
            HeatRateSwap(swap=spark, heat_rate="7.5")


# -- gas and LNG -----------------------------------------------------------------
class TestGas:
    def test_basis_legs_fix_on_different_dates(self) -> None:
        basis = gas_basis_swap(instrument_id="GB-1", **{**DATES, "effective_date": date(2027, 2, 1)},
                               termination_date=date(2027, 2, 28), commodity=NG, index_benchmark=HUB,
                               futures_benchmark=GAS, currency="USD", schedule=MONTHLY,
                               quantity_rule=constant_quantity("10000", "MMBtu"), spread="0.10")
        windows = basis.fixing_windows(date(2027, 2, 1), date(2027, 2, 28))
        assert windows == {"INDEX": (date(2027, 2, 1), date(2027, 2, 28)),
                           "FUTURES": (date(2027, 1, 1), date(2027, 1, 31))}
        inputs = LegInputs(fixings={"SYN.HUB": {date(2027, 2, 1): D("3.20")}, "SYN.GAS": {date(2027, 1, 29): D(3)}})
        legs = {str(leg.leg_id): evaluate_period(leg, basis.swap.periods(leg.leg_id)[0], inputs)
                for leg in basis.swap.legs}
        assert (legs["INDEX"].amount, legs["FUTURES"].amount) == (D(32000), D(31000))  # 3.00 + 0.10 spread

    def test_price_method_rules(self) -> None:
        daily = swap(instrument_id="GAS-1", commodity=NG, benchmark=HUB, unit="MMBtu")
        with pytest.raises(InvalidSwapContractError, match="gas-day boundary"):
            GasSwap(swap=daily, method="daily_average")
        with pytest.raises(InvalidSwapContractError, match="futures rule"):
            GasSwap(swap=swap(instrument_id="GAS-2", commodity=NG, benchmark=HUB, unit="MMBtu", averaging=None),
                    method="final_futures_settlement")
        assert GasSwap(swap=swap(instrument_id="GAS-3", commodity=NG, benchmark=HUB, unit="MMBtu", averaging=None),
                       method="month_index").method.value == "month_index"
        gas_days = LegSchedule(frequency="monthly", payment_lag=PaymentLag(offset=5),
                               day_boundary=DayBoundary.gas_day(start_hour=9, timezone="America/Chicago"))
        DailyIndexSwap(swap=swap(instrument_id="GAS-4", commodity=NG, benchmark=HUB, unit="MMBtu",
                                 schedule=gas_days))

    def test_oil_linked_6_1_3(self) -> None:
        linked = oil_linked_gas_swap(instrument_id="OL-1", **{**DATES, "effective_date": date(2027, 4, 1)},
                                     termination_date=date(2027, 6, 30), commodity=NG, oil_benchmark=BRENT,
                                     lag="6-1-3", slope="0.14", constant="0.5", currency="USD", schedule=MONTHLY,
                                     quantity_rule=constant_quantity("100000", "MMBtu"), fixed_price="11")
        leg = linked.swap.leg("FORMULA")
        windows = {leg.price_rule.fixing_window(p.accrual_start, p.accrual_end)
                   for p in linked.swap.periods("FORMULA")}
        assert windows == {(date(2026, 9, 1), date(2027, 2, 28))}  # one price holds for the quarter
        with pytest.raises(InvalidSwapContractError, match="9-0-1"):
            OilLinkedGasSwap(swap=linked.swap, lag=LaggedAverage.parse("9-0-1"))


# -- oil -------------------------------------------------------------------------
class TestOil:
    def test_crude_on_nearby_futures_needs_its_pinning_rule(self) -> None:
        with pytest.raises(InvalidSwapContractError, match="pins each day"):
            CrudeSwap(swap=swap(instrument_id="CR-1"), price_source="nearby_futures")
        assert CrudeSwap(swap=swap(instrument_id="CR-2"), price_source="assessment").price_source.value == "assessment"

    def test_a_crack_priced_per_tonne_needs_a_stated_barrels_per_tonne(self) -> None:
        fuel = BenchmarkReference(benchmark_id="SYN.FO", currency="USD", unit="t", commodity_id="FO")
        terms = {"instrument_id": "FO-1", **DATES, "termination_date": date(2027, 1, 31), "schedule": MONTHLY,
                 "currency": "USD", "crude": BRENT, "crude_quantity": constant_quantity("1000", "bbl"),
                 "fixed_spread": "0", "common_pricing": CommonPricing.APPLIES}
        with pytest.raises(InvalidSwapLegError, match="physical factor"):
            crack_spread_swap(**terms, products=(ProcessingComponent(leg_id="FUEL_OIL", benchmark=fuel, unit="bbl",
                                                                     price_unit="USD/t"),))
        factor = PhysicalFactor(from_unit="t", to_unit="bbl", factor=D("6.25"), source="Synthetic clause 7",
                                kind="density")
        crack = crack_spread_swap(**terms, products=(ProcessingComponent(
            leg_id="FUEL_OIL", benchmark=fuel, unit="bbl", price_unit="USD/t", conversion_factors=(factor,)),))
        sector = ProductCrackSwap(swap=crack, crude_leg="CRUDE")
        amount = evaluate_period(sector.leg("FUEL_OIL"), sector.swap.periods("FUEL_OIL")[0],
                                 LegInputs(fixings={"SYN.FO": dict.fromkeys(month(1), D(400))}))
        assert amount.amount == D(64000)  # 1,000 bbl / 6.25 = 160 t x 400

    def test_lpg_is_measured_by_mass(self) -> None:
        propane = BenchmarkReference(benchmark_id="SYN.C3", currency="USD", unit="t", commodity_id="C3")
        lpg = swap(instrument_id="LPG-1", benchmark=propane, unit="t", quantity="5000")
        assert LpgSwap(swap=lpg, product="propane", references={"propane": "SYN.C3"})
        with pytest.raises(InvalidSwapContractError, match="mass unit"):
            LpgSwap(swap=swap(instrument_id="LPG-2", benchmark=propane, unit="bbl"), product="propane",
                    references={"propane": "SYN.C3"})


# -- metals ----------------------------------------------------------------------
class TestMetals:
    def test_base_metal_states_side_and_official_price(self) -> None:
        cu = BenchmarkReference(benchmark_id="SYN.CU", currency="USD", unit="t", commodity_id="CU")
        copper = swap(instrument_id="CU-1", benchmark=cu, unit="t", quantity="25")
        assert BaseMetalSwap(swap=copper, price_side="offer", official_price="SYN.CU").price_side.value == "offer"
        with pytest.raises(InvalidSwapContractError, match="not priced"):
            BaseMetalSwap(swap=copper, price_side="mean", official_price="SYN.AL")

    def test_iron_ore_battery_and_precious(self) -> None:
        ore = BenchmarkReference(benchmark_id="SYN.FE62", currency="USD", unit="t", commodity_id="FE")
        with pytest.raises(InvalidSwapContractError, match="content basis"):
            IronOreSwap(swap=swap(instrument_id="FE-1", benchmark=ore, unit="t"))
        basis = ContentBasis(element="Fe", content="0.62")
        assert IronOreSwap(swap=swap(instrument_id="FE-2", benchmark=ore, unit="t"), content_basis=basis)
        lce = BenchmarkReference(benchmark_id="SYN.LCE", currency="USD", unit="t", commodity_id="LCE")
        factor = PhysicalFactor(from_unit="t", to_unit="t", factor=D("0.1879"), source="Synthetic Li content",
                                kind="contained metal")
        battery = BatteryMetalSwap(swap=swap(instrument_id="LI-1", benchmark=lce, unit="t"),
                                   chemical_form="lithium carbonate", contained_factor=factor)
        assert battery.contained("10") == D("1.8790")
        gold = BenchmarkReference(benchmark_id="SYN.AU", currency="USD", unit="troy_oz", commodity_id="AU")
        precious = PreciousMetalSwap(swap=swap(instrument_id="AU-1", benchmark=gold, unit="troy_oz"),
                                     fineness="0.995")
        assert precious.fine_weight("400") == D("398.000")

    def test_quotational_period_hedge(self) -> None:
        cu = BenchmarkReference(benchmark_id="SYN.CU", currency="USD", unit="t", commodity_id="CU")
        qp = calendar_spread_swap(instrument_id="QP-1", **DATES, termination_date=date(2027, 3, 31),
                                  commodity=CommodityReference(commodity_id="CU"), benchmark=cu, currency="USD",
                                  schedule=MONTHLY, offset_months=2, quantity="100", unit="t")
        assert QuotationalPeriodSwap(swap=qp, months_apart=2)
        with pytest.raises(InvalidSwapContractError, match="2 month"):
            QuotationalPeriodSwap(swap=qp, months_apart=1)


# -- agriculture -----------------------------------------------------------------
class TestAgriculture:
    def test_grains_in_cents_on_a_crop_year(self) -> None:
        corn = BenchmarkReference(benchmark_id="SYN.CORN", currency="USD", unit="bu", commodity_id="CORN")
        terms = {"benchmark": corn, "unit": "bu", "quantity": "50000", "fixed_price": "450"}
        with pytest.raises(InvalidSwapContractError, match="0.01"):
            GrainSwap(swap=swap(instrument_id="C-1", **terms), crop_year_start_month=9, quoted_in_cents=True)
        quarterly = LegSchedule(frequency="quarterly", payment_lag=PaymentLag(offset=5))
        with pytest.raises(InvalidSwapContractError, match="straddles"):
            GrainSwap(swap=swap(instrument_id="C-2", **terms, termination_date=date(2027, 9, 30),
                                schedule=quarterly), crop_year_start_month=9)
        grain = GrainSwap(swap=swap(instrument_id="C-3", **terms, termination_date=date(2027, 10, 31)),
                          crop_year_start_month=9)
        assert grain.mixes_crop_years and crop_year(date(2027, 9, 1), 9) == 2027

    def test_crush_yields(self) -> None:
        crush = crush_spread_swap(
            instrument_id="CRUSH-1", **DATES, termination_date=date(2027, 1, 31), schedule=MONTHLY, currency="USD",
            soybeans=BenchmarkReference(benchmark_id="SYN.SOY", currency="USD", commodity_id="SOY"),
            soybean_quantity=constant_quantity("5000", "bu"),
            meal=ProcessingComponent(leg_id="MEAL", benchmark=BenchmarkReference(benchmark_id="SYN.MEAL",
                                                                                 commodity_id="MEAL"),
                                     unit="short_ton", ratio="0.022"),
            oil=ProcessingComponent(leg_id="OIL", benchmark=BenchmarkReference(benchmark_id="SYN.OIL",
                                                                               commodity_id="SOYOIL"),
                                    unit="lb", ratio="11"),
            fixed_spread="1.20", common_pricing=CommonPricing.APPLIES)
        assert CrushSwap(swap=crush, meal_yield="0.022", oil_yield="11")
        with pytest.raises(InvalidSwapContractError, match="yield"):
            CrushSwap(swap=crush, meal_yield="0.024", oil_yield="11")

    def test_announced_prices_settle_on_one_price(self) -> None:
        milk = BenchmarkReference(benchmark_id="SYN.MILK", currency="USD", unit="cwt", commodity_id="MILK")
        with pytest.raises(InvalidSwapContractError, match="one published price"):
            AnnouncedPriceSwap(swap=swap(instrument_id="M-1", benchmark=milk, unit="cwt"), product="class III milk",
                               price_kind="announced")


# -- environmental, freight, industrial ------------------------------------------
class TestOtherSectors:
    def test_clean_spark_adds_an_emissions_leg(self) -> None:
        clean = clean_spread_swap(
            instrument_id="CLEAN-1", **DATES, termination_date=date(2027, 1, 31), power=PWR,
            fuel=ProcessingComponent(leg_id="GAS", benchmark=GAS, unit="MMBtu", ratio="8", output=False),
            carbon=CARBON, emission_factor="0.37", power_quantity=constant_quantity("1000", "MWh"),
            fixed_spread="0", currency="USD", schedule=MONTHLY, common_pricing=CommonPricing.APPLIES)
        assert clean.swap.periods("EMISSIONS")[0].quantity == D(370)
        days = month(1)
        inputs = LegInputs(fixings={"SYN.PWR": dict.fromkeys(days, D(60)), "SYN.GAS": dict.fromkeys(days, D(5)),
                                    "SYN.EUA": dict.fromkeys(days, D(20))})
        (group,) = netting_groups(clean.swap, inputs)
        assert group.payments[0].amount == D(12600)  # 60,000 - 40,000 - 7,400

    def test_certificate_needs_a_vintage(self) -> None:
        rec = BenchmarkReference(benchmark_id="SYN.REC", currency="USD", unit="MWh", commodity_id="REC")
        with pytest.raises(InvalidSwapContractError, match="vintage"):
            CertificateSwap(swap=swap(instrument_id="REC-1", benchmark=rec, unit="MWh"), programme="SYN",
                            vintage=0)

    def test_freight_on_days_and_more_than_one_settlement(self) -> None:
        tc = BenchmarkReference(benchmark_id="SYN.TC5", currency="USD", unit="day", commodity_id="FREIGHT")
        assert FreightSwap(swap=swap(instrument_id="FR-1", benchmark=tc, unit="day", quantity="30"),
                           route="SYN-TC5", basis="days")
        with pytest.raises(InvalidSwapContractError, match="forward freight agreement"):
            FreightSwap(swap=swap(instrument_id="FR-2", benchmark=tc, unit="day", quantity="30",
                                  termination_date=date(2027, 1, 31)), route="SYN-TC5", basis="days")
        with pytest.raises(InvalidSwapContractError, match="tonnes"):
            FreightSwap(swap=swap(instrument_id="FR-3", benchmark=tc, unit="day"), route="SYN-C3", basis="tonnes")

    def test_monthly_assessments_are_not_averaged(self) -> None:
        pp = BenchmarkReference(benchmark_id="SYN.PP", currency="USD", unit="t", commodity_id="PP")
        with pytest.raises(InvalidSwapContractError, match="one published price"):
            IndustrialSwap(swap=swap(instrument_id="PP-1", benchmark=pp, unit="t"), product="polypropylene",
                           publication="monthly")
        assert IndustrialSwap(swap=swap(instrument_id="PP-2", benchmark=pp, unit="t", averaging=None),
                              product="polypropylene", publication="monthly")
