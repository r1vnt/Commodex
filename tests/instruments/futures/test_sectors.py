"""Section 17: sector contracts wrapping generic futures."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import pytest

from commodex.instruments import futures as fu
from commodex.instruments.base.references import (
    BenchmarkReference,
    GradeReference,
    LocationReference,
)
from commodex.instruments.futures import contracts as fc
from commodex.instruments.futures import sectors as sx
from commodex.instruments.futures import structures as st
from commodex.instruments.futures.delivery import DeliveryCandidate
from commodex.instruments.futures.exceptions import FuturesError
from commodex.instruments.observables.types import CommodityReference

from .test_expiry import (
    CAL27,
    CASCADE,
    MARKET,
    MONTH,
    RULES,
    child_lifecycle,
    listed,
    power,
    spec,
    utc,
)

MARCH = fu.FuturesMaturity.monthly(2027, 3)
EVENTS = {"FTD": date(2026, 1, 5), "LTD": date(2027, 2, 26)}


def economics(size, unit, quote, tick="0.01", **kw):
    return fu.ContractEconomics(contract_size=size, size_unit=unit, currency="USD", quotation_unit=quote,
                                tick_size=D(tick), **kw)


def physical(pid, commodity, econ, *, style="single_window", locations=(), grades=(), registry_id=None,
             warrant_system=None, maturity=MARCH, variation="settled_to_market", **events):
    product = fu.FuturesProduct(
        product_id=pid, specification=spec(pid), commodity=CommodityReference(commodity_id=commodity),
        market_reference=MARKET, economics=econ,
        settlement_terms=fu.FuturesSettlementTerms(final_settlement="physical", variation=variation,
                                                   final_price=fu.FinalPriceTerms(source="exchange_settlement")),
        delivery_terms=fu.FuturesDeliveryTerms(
            delivery_style=style, registry_id=registry_id, warrant_system=warrant_system,
            locations=tuple(LocationReference(location_id=loc) for loc in locations),
            grades=tuple(GradeReference(grade_id=g) for g in grades)))
    return listed(product, maturity, **(events or EVENTS))


def cash(pid, commodity, econ, *, source="index_fixing", observable="SYN.IDX", maturity=MARCH):
    product = fc.cash_settled_product(
        product_id=pid, specification=spec(pid), commodity=CommodityReference(commodity_id=commodity),
        market_reference=MARKET, economics=econ,
        final_price=fu.FinalPriceTerms(source=source, observable_id=observable))
    return listed(product, maturity, **EVENTS)


def averaged(pid, commodity, econ, observable="SYN.IDX", maturity=MARCH):
    product = fc.average_price_product(product_id=pid, specification=spec(pid),
                                       commodity=CommodityReference(commodity_id=commodity), market_reference=MARKET,
                                       economics=econ, observable_id=observable)
    return listed(product, maturity, **EVENTS)


def bench(benchmark_id="SYN.IDX"):
    return BenchmarkReference(benchmark_id=benchmark_id)


# ------------------------------------------------------------------------------------------------ energy


class TestEnergy:
    def test_crude_physical_and_cash_variants(self) -> None:
        wti = physical("CL", "CRUDE", economics(1000, "bbl", "USD/bbl"), locations=("SYN.CUSHING",),
                       grades=("LIGHT.SWEET", "MEDIUM.SOUR"))
        crude = sx.CrudeOilFuture(contract=wti, delivery_mode="pipeline", delivery_points={"SYN.CUSHING"},
                                  grade_differentials={"LIGHT.SWEET": 0, "MEDIUM.SOUR": "-0.50"},
                                  differential_source="rule 200")
        assert crude.grade_differential("MEDIUM.SOUR") == D("-0.50")
        assert crude.grade_differential("HEAVY") is None  # not stated, not zero
        assert crude.adjustment_terms().grade_differentials["MEDIUM.SOUR"] == D("-0.50")
        with pytest.raises(FuturesError, match="pipeline or terminal"):
            sx.CrudeOilFuture(contract=wti)
        with pytest.raises(FuturesError, match="does not list"):
            sx.CrudeOilFuture(contract=wti, delivery_mode="pipeline", grade_differentials={"HEAVY": 1},
                              differential_source="x")
        index = averaged("BAV", "CRUDE", economics(1000, "bbl", "USD/bbl"), observable="SYN.BRENT")
        assert sx.CrudeOilFuture(contract=index, index=bench("SYN.BRENT")).index.benchmark_id == "SYN.BRENT"
        with pytest.raises(FuturesError, match="not the stated index"):
            sx.CrudeOilFuture(contract=index, index=bench("SYN.OTHER"))

    def test_refined_seasonal_grades_and_stated_density(self) -> None:
        rbob = cash("RB", "GASOLINE", economics(42000, "gal", "USD/gal", "0.0001"))
        summer = sx.SeasonalGrade(grade_id="SUMMER", start=(5, 1), end=(9, 15))
        winter = sx.SeasonalGrade(grade_id="WINTER", start=(9, 16), end=(4, 30))
        density = sx.PhysicalFactor(from_unit="m3", to_unit="t", factor="0.745", source="product spec",
                                    kind="density")
        product = sx.RefinedProductFuture(contract=rbob, product="gasoline", seasonal_grades=(summer, winter),
                                          density=density)
        assert product.basis is sx.QuotationBasis.VOLUME
        assert product.grade_on(date(2027, 7, 1)) == "SUMMER" and product.grade_on(date(2027, 1, 10)) == "WINTER"
        summer_only = sx.RefinedProductFuture(contract=rbob, product="gasoline", seasonal_grades=(summer,))
        assert summer_only.grade_on(date(2027, 1, 10)) is None
        with pytest.raises(FuturesError, match="no seasonal grade is stated"):
            summer_only.require_grade_on(date(2027, 1, 10))
        with pytest.raises(FuturesError, match="covers"):
            sx.RefinedProductFuture(contract=rbob, product="gasoline", seasonal_grades=(summer,), full_year=True)
        tonnes = product.convert(42000, "gal", "t")
        assert tonnes.value == 42000 * D("0.003785411784") * D("0.745") and tonnes.exact
        assert not product.convert(100, "t", "gal").exact  # 1 / 0.003785411784 does not terminate
        with pytest.raises(FuturesError, match="physical factor"):
            sx.RefinedProductFuture(contract=rbob, product="gasoline").convert(1, "gal", "t")
        with pytest.raises(FuturesError, match="overlap"):
            sx.RefinedProductFuture(contract=rbob, product="gasoline", seasonal_grades=(
                summer, sx.SeasonalGrade(grade_id="X", start=(9, 1), end=(10, 1))))

    def test_coal_index_average_and_energy_basis(self) -> None:
        coal = averaged("MTF", "COAL", economics(1000, "t", "USD/t", "0.05"), observable="SYN.COAL")
        basis = sx.PhysicalFactor(from_unit="kg", to_unit="kcal", factor=6000, source="NAR basis",
                                  kind="calorific value")
        future = sx.CoalFuture(contract=coal, index=bench("SYN.COAL"), energy_basis=basis)
        assert future.energy_per_contract().value == D(6_000_000_000)
        with pytest.raises(FuturesError, match="period_average"):
            sx.LngFuture(contract=cash("JKM", "LNG", economics(10000, "MMBtu", "USD/MMBtu", "0.001")),
                         index=bench())

    def test_biofuel_certificates(self) -> None:
        fame = physical("FAME", "BIODIESEL", economics(100, "t", "USD/t"), locations=("SYN.ARA",))
        bio = sx.BiofuelFuture(contract=fame, product_specification="SYN.FUEL.STD", certificate_schemes={"SCHEME.A"},
                               requires_certificates=True)
        check = bio.check_certificates([
            sx.CertificateReference(scheme="SCHEME.A", certificate_id="C1", quantity=60, unit="t"),
            sx.CertificateReference(scheme="SCHEME.B", certificate_id="C2", quantity=40, unit="t"),
        ], quantity=100, unit="t")
        assert check.covered == 60 and check.shortfall == 40 and not check.satisfied
        assert check.rejected == (("C2", "scheme SCHEME.B is not accepted"),)
        with pytest.raises(FuturesError, match="accepted schemes"):
            sx.BiofuelFuture(contract=fame, product_specification="x", requires_certificates=True)


# --------------------------------------------------------------------------------------- power and gas


PEAK = fc.DeliveryPeriodRules(rate=1, rate_unit="MW", interval="hour", quantity_unit="MWh", timezone="Europe/Berlin",
                              shape=fc.DeliveryShape(name="peak", hours=range(8, 20), weekdays=range(5)))


class TestPowerAndGas:
    def test_base_hours_daylight_saving_and_negative_prices(self) -> None:
        base = sx.PowerFuture(contract=listed(MONTH, MARCH, LTD=date(2027, 2, 26)), load="base")
        assert base.hours() == 743 and base.quantity() == D(743)
        assert base.daylight_saving_days() == (sx.DaylightSavingDay(day=date(2027, 3, 28), hours=23),)
        assert base.check_price("-12.50") == D("-12.50")
        strict = sx.PowerFuture(contract=base.contract, load="base", negative_prices=False)
        with pytest.raises(FuturesError, match="negative"):
            strict.check_price(-1)

    def test_peak_hours_come_from_a_named_market_rule(self) -> None:
        march = listed(power("DEPM", "monthly", rules=PEAK), MARCH, LTD=date(2027, 2, 26))
        with pytest.raises(FuturesError, match="market-specific"):
            sx.PowerFuture(contract=march, load="peak")
        with pytest.raises(FuturesError, match="baseload"):
            sx.PowerFuture(contract=march, load="base")
        peak = sx.PowerFuture(contract=march, load="peak", load_source="SYN exchange peak definition")
        assert peak.hours() == 23 * 12  # 23 weekdays, 08:00-20:00
        assert sx.hours_by_maturity([peak]) == {"DEPM-2027-03": 276}

    def test_power_cascade_uses_the_stated_map(self) -> None:
        year = sx.PowerFuture(contract=CAL27, load="base", cascade=CASCADE)
        plan = year.plan_cascade(lifecycle_for=child_lifecycle)
        assert len(plan.children) == 6 and plan.children_quantity == D(8760)
        with pytest.raises(FuturesError, match="states no cascade"):
            sx.PowerFuture(contract=CAL27, load="base").plan_cascade()
        assert RULES.timezone == "Europe/Berlin"

    def test_gas_days_and_ratable_delivery(self) -> None:
        rules = fc.DeliveryPeriodRules(rate=1000, rate_unit="MWh/d", interval="day", quantity_unit="MWh",
                                       timezone="Europe/London", day_start_hour=5)
        product = fc.delivery_period_product(
            product_id="NBP", specification=spec("NBP"), commodity=CommodityReference(commodity_id="GAS"),
            market_reference=MARKET, economics=fu.ContractEconomics(contract_size=1000, size_unit="MWh",
                                                                    currency="GBP", quotation_unit="GBP/MWh",
                                                                    tick_size=D("0.01")),
            settlement_terms=fu.FuturesSettlementTerms(final_settlement="physical",
                                                       final_price=fu.FinalPriceTerms(source="exchange_settlement")),
            delivery_terms=fu.FuturesDeliveryTerms(delivery_style="full_period",
                                                   locations=(LocationReference(location_id="SYN.NBP"),)),
            rules=rules)
        march = listed(product, MARCH, LTD=date(2027, 2, 26))
        gas = sx.GasFuture(contract=march, hub="SYN.NBP", gas_day_start_hour=5, timezone="Europe/London")
        assert gas.gas_day(utc(2027, 3, 10, 4)) == date(2027, 3, 9)  # before 05:00 local: previous gas day
        start, end = gas.gas_day_bounds(date(2027, 3, 27))  # clocks go forward during this gas day
        assert (end - start).total_seconds() == 23 * 3600
        start, end = gas.gas_day_bounds(date(2027, 3, 28))
        assert (end - start).total_seconds() == 24 * 3600
        schedule = gas.ratable_schedule()
        assert len(schedule) == 31 and all(q == 1000 for _, q in schedule)
        with pytest.raises(FuturesError, match="day start"):
            sx.GasFuture(contract=march, hub="SYN.NBP", gas_day_start_hour=6, timezone="Europe/London")
        with pytest.raises(FuturesError, match="basis benchmark"):
            sx.GasFuture(contract=march, hub="SYN.NBP", gas_day_start_hour=5, timezone="Europe/London",
                         basis_benchmark=bench("SYN.HH"))


# ------------------------------------------------------------------------------------------------ metals


def prompt_product(variation="settled_to_market"):
    return fc.daily_prompt_product(
        product_id="AH", specification=spec("ALUMINIUM"), commodity=CommodityReference(commodity_id="ALUMINIUM"),
        market_reference=MARKET, economics=economics(25, "t", "USD/t", "0.5"),
        settlement_terms=fu.FuturesSettlementTerms(final_settlement="physical", variation=variation,
                                                   final_price=fu.FinalPriceTerms(source="exchange_settlement")),
        delivery_terms=fu.FuturesDeliveryTerms(delivery_style="warrant_transfer", warrant_system="SYN.WARRANTS",
                                               locations=(LocationReference(location_id="SYN.WAREHOUSE"),)))


def prompt(product, day, ltd):
    return listed(product, fc.prompt_maturity(day), FTD=date(2026, 1, 5), LTD=ltd)


class TestMetals:
    def test_daily_prompt_variation_follows_the_terms(self) -> None:
        daily = sx.BaseMetalFuture(contract=prompt(prompt_product(), date(2027, 3, 17), date(2027, 3, 15)))
        assert daily.variation is sx.PromptVariation.DAILY
        with pytest.raises(FuturesError, match="settlement chain"):
            daily.prompt_settlement([], prompt_price=1)
        product = prompt_product("collateralised_to_market")
        near = prompt(product, date(2027, 3, 17), date(2027, 3, 15))
        far = prompt(product, date(2027, 6, 16), date(2027, 6, 14))
        metal = sx.BaseMetalFuture(contract=near, approved_brands={"BRAND.A"}, brand_source="SYN approved list")
        assert metal.variation is sx.PromptVariation.AT_PROMPT
        buy_near, sell_far = sx.carry_trades(carry_id="C1", near=near, far=far, direction="borrowing", contracts=5,
                                             near_price=2500, spread="12.5", convention="far_minus_near",
                                             account_id="A1",
                                             executed_at=utc(2027, 3, 1))
        assert (buy_near.side, sell_far.side) == (fu.TradeSide.BUY, fu.TradeSide.SELL)
        assert sell_far.price - buy_near.price == D("12.5")
        assert buy_near.metadata.attributes["carry_leg"] == "near"
        sell = fu.FuturesTrade(trade_id="T2", instrument=near, account_id="A1", side="sell", contracts=2,
                               price=D(2510), executed_at=utc(2027, 3, 2))
        settled = metal.prompt_settlement([buy_near, sell], prompt_price=2520)
        assert settled.amount == 5 * 25 * 20 - 2 * 25 * 10 and settled.contracts == 3
        assert settled.settles_on == date(2027, 3, 17)
        assert metal.deliverable_spec().brands == frozenset({"BRAND.A"})
        lend = sx.carry_trades(carry_id="C3", near=near, far=far, direction="lending", contracts=1,
                               near_price=2500, spread="12.5", convention="near_minus_far", account_id="A1",
                               executed_at=utc(2027, 3, 1))
        assert lend[0].side is fu.TradeSide.SELL and lend[1].price == D("2487.5")
        assert lend[1].metadata.attributes["carry_convention"] == "near_minus_far"
        with pytest.raises(FuturesError, match="after the near"):
            sx.carry_trades(carry_id="C2", near=far, far=near, direction="lending", contracts=1, near_price=1,
                            spread=0, convention="far_minus_near", account_id="A1",
                            executed_at=utc(2027, 3, 1))

    def test_precious_bars_and_fine_weight(self) -> None:
        gold = physical("GC", "GOLD", economics(12, "kg", "USD/kg", "0.1"), style="warrant_transfer",
                        warrant_system="SYN.VAULT.WARRANTS", locations=("SYN.VAULT",))
        metal = sx.PreciousMetalFuture(contract=gold, minimum_fineness="0.995", bar_unit="kg", bar_weight="12.5",
                                       bar_tolerance="0.04", vault_locations={"SYN.VAULT"})
        good = metal.check_bar(gross_weight="12.4", fineness="0.9999", unit="kg")
        assert good.acceptable and good.fine_weight == D("12.39876")
        heavy = metal.check_bar(gross_weight="13.2", fineness="0.99", unit="kg")
        assert not heavy.acceptable and len(heavy.reasons) == 2

    def test_content_bases(self) -> None:
        ore = averaged("FE", "IRON.ORE", economics(100, "t", "USD/t"), observable="SYN.FE62")
        fe = sx.FerrousFuture(contract=ore, index=bench("SYN.FE62"),
                              content=sx.ContentBasis(element="Fe", basis="dry", reference_content="0.62"))
        assert fe.contained(100) == 62 and fe.contained(100, "0.58") == 58
        lithium = cash("LI", "LITHIUM", economics(1, "t", "USD/t"), observable="SYN.LI")
        li = sx.BatteryMetalFuture(contract=lithium, assessment=bench("SYN.LI"), content=sx.ContentBasis(
            element="Li", basis="contained", chemical_form="lithium carbonate", reference_content="0.188"))
        assert li.contained_metal(1000) == 188
        with pytest.raises(FuturesError, match="chemical form"):
            sx.BatteryMetalFuture(contract=lithium, assessment=bench("SYN.LI"),
                                  content=sx.ContentBasis(element="Li", basis="contained"))


# ------------------------------------------------------------------------------------------ agriculture


def corn(month):
    econ = economics(5000, "bu", "USc/bu", "0.25", price_scale=D("0.01"))
    return physical("ZC", "CORN", econ, locations=("SYN.ILLINOIS",), maturity=fu.FuturesMaturity.monthly(2027, month))


class TestAgriculture:
    def test_old_to_new_crop_is_flagged(self) -> None:
        crop_year = sx.CropYear(start_month=9)
        july, dec = corn(7), corn(12)
        grain = sx.GrainFuture(contract=july, crop_year=crop_year, delivery_document="shipping_certificate")
        assert grain.quoted_in_cents and grain.crop == "2026/27"
        assert not grain.roll_to(corn(3)).crosses
        flag = grain.roll_to(dec)
        assert flag.crosses and flag.second_crop == "2027/28" and "different harvests" in flag.note
        assigned = sx.CropYear(start_month=9, assignments={str(dec.instrument_id): 2026}, source="exchange notice")
        assert not sx.crop_transition(july, dec, assigned).crosses  # the exchange's assignment wins
        spread = st.calendar_spread("N7Z7", july, dec, buyer_buys="near", source="venue")
        assert len(sx.crop_transitions_in(spread.definition, crop_year)) == 1
        with pytest.raises(FuturesError, match="certificates or warehouse receipts"):
            sx.GrainFuture(contract=july, crop_year=crop_year)

    def test_softs_origin_grade_location_and_age(self) -> None:
        coffee = physical("KC", "COFFEE", economics(37500, "lb", "USc/lb", "0.05", price_scale=D("0.01")),
                          locations=("SYN.PORT.A", "SYN.PORT.B"), grades=("G1", "G2"))
        soft = sx.SoftFuture(contract=coffee, origin_differentials={"ORIGIN.A": 0, "ORIGIN.B": "-4"},
                             grade_differentials={"G1": 0, "G2": "-1"}, location_allowances={"SYN.PORT.A": 0, "SYN.PORT.B": "-0.5"},
                             source="SYN rules")
        candidate = DeliveryCandidate(quantity=37500, unit="lb", grade="G2", location="SYN.PORT.B",
                                      origin="ORIGIN.B", delivery_day=date(2027, 3, 10))
        adjustments = soft.invoice_adjustments(candidate)
        assert adjustments.differential == D("-5.5")
        assert [line.term for line in adjustments.lines][-1] == "origin_differential"
        assert soft.deliverable_spec().origins == frozenset({"ORIGIN.A", "ORIGIN.B"})
        with pytest.raises(FuturesError, match="origin differential"):
            soft.invoice_adjustments(DeliveryCandidate(quantity=1, unit="lb", grade="G1", location="SYN.PORT.A",
                                                       origin="ORIGIN.C"))


# ------------------------------------------------------------------------------------ livestock, dairy


class TestLivestockAndDairy:
    def test_live_delivery_weight_and_grade(self) -> None:
        cattle = physical("LE", "CATTLE", economics(40000, "lb", "USc/lb", "0.025", price_scale=D("0.01")),
                          locations=("SYN.YARD",), grades=("CHOICE", "SELECT"))
        future = sx.LivestockFuture(contract=cattle, weight_unit="lb", source="SYN rules", weight_bands=(
            sx.WeightBand(low=1050, high=1500), sx.WeightBand(low=1500, high=1600, differential="-3")),
            grade_adjustments={"CHOICE": 0, "SELECT": "-4"})
        assert future.settlement is sx.LivestockSettlement.LIVE_DELIVERY
        lot = future.adjustment(average_weight=1550, unit="lb", grade="SELECT")
        assert lot.deliverable and lot.differential == D(-7)
        assert future.adjustment(grade="CHOICE").missing == ("average weight",)
        assert not future.adjustment(average_weight=1700, unit="lb", grade="CHOICE").deliverable

    def test_index_livestock_and_dairy_announced_price(self) -> None:
        hogs = cash("HE", "HOGS", economics(40000, "lb", "USc/lb", "0.025", price_scale=D("0.01")),
                    observable="SYN.HOG.INDEX")
        assert sx.LivestockFuture(contract=hogs, index=bench("SYN.HOG.INDEX")).settlement \
            is sx.LivestockSettlement.INDEX
        milk = cash("DC", "MILK", economics(200000, "lb", "USD/cwt"), observable="SYN.CLASS3")
        assert sx.DairyFuture(contract=milk, announced_price=bench("SYN.CLASS3")).announced_price
        with pytest.raises(FuturesError, match="cash-settled"):
            sx.DairyFuture(contract=corn(3), announced_price=bench())


# ------------------------------------------------------------------------- environmental, freight, other


class TestEnvironmentalFreightIndustrial:
    def test_carbon_vintages_registry_and_deadlines(self) -> None:
        eua = physical("EUA", "CARBON", economics(1000, "t", "USD/t"), style="registry_transfer",
                       registry_id="SYN.REGISTRY")
        carbon = sx.CarbonAllowanceFuture(
            contract=eua, eligibility=sx.UnitEligibility(first_vintage=2021, last_vintage=2030),
            compliance_deadlines=(sx.ComplianceDeadline(period="2026", surrender_by=date(2027, 9, 30)),))
        assert carbon.eligibility.registry_id == "SYN.REGISTRY"
        check = carbon.check_lots([sx.UnitLot(quantity=600, vintage=2025, registry_id="SYN.REGISTRY"),
                                   sx.UnitLot(quantity=400, vintage=2019, registry_id="SYN.REGISTRY"),
                                   sx.UnitLot(quantity=400)], contracts=1)
        assert check.eligible_quantity == 600 and check.shortfall == 400
        assert check.incomplete[0].missing == ("vintage", "registry") and not check.satisfied
        assert carbon.delivers_before_deadline("2026")
        assert carbon.next_deadline(date(2027, 1, 1)).period == "2026"
        with pytest.raises(FuturesError, match="eligible programmes"):
            sx.OffsetFuture(contract=eua, eligibility=sx.UnitEligibility(first_vintage=2021))
        offsets = sx.OffsetFuture(contract=eua, eligibility=sx.UnitEligibility(
            programmes={"PROG.A"}, project_types={"forestry"}, excluded_projects={"P9"}))
        assert not offsets.eligibility.check(sx.UnitLot(quantity=1, programme="PROG.A", project_type="forestry",
                                                        project_id="P9", registry_id="SYN.REGISTRY")).eligible

    def test_freight_route_average(self) -> None:
        econ = fu.ContractEconomics(contract_size=1, size_unit="day", currency="USD", quotation_unit="USD/day",
                                    tick_size=D(1))
        ffa = averaged("TC5", "FREIGHT", econ, observable="SYN.TC")
        freight = sx.FreightFuture(contract=ffa, routes=(sx.RouteWeight(route_id="R1", weight="0.5"),
                                                         sx.RouteWeight(route_id="R2", weight="0.5")),
                                   route_source="SYN basket")
        assert freight.basis is sx.FreightBasis.DAY
        days = {date(2027, 3, 1): {"R1": 20000, "R2": 22000}, date(2027, 3, 2): {"R1": 21000}}
        assert freight.daily_index(days) == {date(2027, 3, 1): D(21000), date(2027, 3, 2): None}
        assert freight.missing_days(days) == (date(2027, 3, 2),)
        final = freight.final_price(days, published_at=utc(2027, 3, 31, 18), received_at=utc(2027, 3, 31, 18))
        assert final.status.value == "estimate"  # a partial average never settles
        with pytest.raises(FuturesError, match="exactly 1"):
            sx.FreightFuture(contract=ffa, routes=(sx.RouteWeight(route_id="R1", weight="0.6"),))

    def test_industrial_stated_unit_grades_and_quality(self) -> None:
        lumber = physical("LBR", "LUMBER", economics(27500, "board_ft", "USD/board_ft"),
                          locations=("SYN.MILL",), grades=("KD.2X4",))
        limit = sx.QualityLimit(parameter="moisture", unit="%", maximum=19)
        future = sx.IndustrialFuture(contract=lumber, material="lumber", stated_unit="board_ft",
                                     quality_limits=(limit,))
        missing = future.check_quality([])
        assert not missing.passed and missing.missing == ("moisture",)
        wet = future.check_quality([sx.Measurement(parameter="moisture", value=21, unit="%")])
        assert wet.failures[0].note == "above maximum"
        with pytest.raises(FuturesError, match="size unit"):
            sx.IndustrialFuture(contract=lumber, material="lumber", stated_unit="m3")
