"""Section 16: spreads and strips."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D
from decimal import localcontext

import pytest

from commodex.instruments import futures as fu
from commodex.instruments.base.references import LocationReference
from commodex.instruments.futures import contracts as fc
from commodex.instruments.futures import positions as fp
from commodex.instruments.futures import structures as st
from commodex.instruments.futures import trading as ft
from commodex.instruments.futures.enums import FuturesStructure
from commodex.instruments.futures.exceptions import FuturesError
from commodex.instruments.observables.types import CommodityReference

from .test_expiry import BRENT, BRENT_PRODUCT, MARKET, listed, spec, utc

APRIL = listed(BRENT_PRODUCT, fu.FuturesMaturity.monthly(2027, 4), FTD=date(2026, 1, 5), LTD=date(2027, 2, 26))
MAY = listed(BRENT_PRODUCT, fu.FuturesMaturity.monthly(2027, 5), FTD=date(2026, 1, 5), LTD=date(2027, 3, 31))
JUNE = listed(BRENT_PRODUCT, fu.FuturesMaturity.monthly(2027, 6), FTD=date(2026, 1, 5), LTD=date(2027, 4, 30))


def product(pid, commodity, size, unit, quote, tick, **kw):
    return fc.cash_settled_product(
        product_id=pid, specification=spec(pid), commodity=CommodityReference(commodity_id=commodity),
        market_reference=MARKET, economics=fu.ContractEconomics(contract_size=size, size_unit=unit, currency="USD",
                                                                quotation_unit=quote, tick_size=D(tick), **kw))


def monthly(prod, month=3):
    return listed(prod, fu.FuturesMaturity.monthly(2027, month), FTD=date(2026, 1, 5), LTD=date(2027, 1, 29))


RBOB = monthly(product("RB", "GASOLINE", 42000, "gal", "USD/gal", "0.0001"))
HEAT = monthly(product("HO", "DISTILLATE", 42000, "gal", "USD/gal", "0.0001"))
POWER = monthly(product("PW", "POWER", 1, "MWh", "USD/MWh", "0.01"))
GAS = monthly(product("NG", "GAS", 10000, "MMBtu", "USD/MMBtu", "0.001"))
WHEAT_CENTS = monthly(product("ZW", "WHEAT", 5000, "bu", "USc/bu", "0.25", price_scale=D("0.01")))
WTI = monthly(product("CL", "WTI", 1000, "bbl", "USD/bbl", "0.01"))
B, A, M, J = (str(i.instrument_id) for i in (BRENT, APRIL, MAY, JUNE))


class TestCalendarAndButterflies:
    def test_calendar_spread_states_its_convention_and_executes_as_outright_legs(self) -> None:
        spread = st.calendar_spread("BZ-H7J7", BRENT, APRIL, buyer_buys="near", source="venue rule 4.2",
                                    listed_spread_id="BZ:H7-J7")
        d = spread.definition
        assert d.sign.quoted_as == "near minus deferred" and d.sign.source == "venue rule 4.2"
        assert d.quoted({B: "70.50", A: "70.00"}) == D("0.50")
        assert spread.to_payoff("P", quantity=1000).evaluate({B: D("70.50"), A: D("70.00")}).value == D(500)
        reverse = st.calendar_spread("X", BRENT, APRIL, buyer_buys="deferred", source="other venue")
        assert reverse.definition.quoted({B: "70.50", A: "70.00"}) == D("-0.50")
        assert [leg.contracts for leg in reverse.definition.legs] == [-1, 1]
        with pytest.raises(FuturesError, match="one product"):
            st.calendar_spread("X", BRENT, RBOB, buyer_buys="near", source="s")

        strategy = d.strategy()
        assert strategy.structure is FuturesStructure.SPREAD and str(strategy.strategy_id) == "BZ:H7-J7"
        execution = ft.SpreadExecution(execution_id="E1", strategy=strategy, account_id="A1", side="buy",
                                       packages=5, package_price=D("0.50"), executed_at=utc(2027, 1, 20, 14))
        allocation = ft.allocate_legs(strategy, D("0.50"), {A: D("70.00")})
        ledger = st.book_structure_execution(fp.PositionLedger.with_accounts({"A1": "net"}), execution, allocation)
        at = utc(2027, 1, 21)
        assert ledger.holding("A1", BRENT, as_of=at).net_contracts == 5
        assert ledger.holding("A1", APRIL, as_of=at).net_contracts == -5
        assert {e.instrument.instrument_id for e in ledger.events} == {BRENT.instrument_id, APRIL.instrument_id}
        assert d.leg_expiries() == {"near": date(2027, 1, 29), "deferred": date(2027, 2, 26)}

    def test_butterfly_and_condor_ratios_balance_and_match_their_payoffs(self) -> None:
        fly = st.butterfly("FLY", [BRENT, APRIL, MAY], buyer_buys="wings", source="venue")
        prices = {B: D(82), A: D(80), M: D(79)}
        assert fly.definition.quoted(prices) == D(1)
        assert fly.to_payoff("F").evaluate(prices).value == D(1)
        body = st.butterfly("FLY2", [BRENT, APRIL, MAY], buyer_buys="body", source="venue")
        assert body.definition.value(prices) == D(-1) and body.definition.quoted(prices) == D(1)
        with pytest.raises(FuturesError, match="balance"):
            st.butterfly("BAD", [BRENT, APRIL, MAY], ratios=(1, 1, 1), buyer_buys="wings", source="venue")
        cnd = st.condor("CND", [BRENT, APRIL, MAY, JUNE], buyer_buys="wings", source="venue")
        four = {B: D(85), A: D(82), M: D(80), J: D(79)}
        assert cnd.definition.quoted(four) == D(2) == cnd.to_payoff("C").evaluate(four).value
        assert cnd.definition.strategy().structure is FuturesStructure.MULTI_LEG


class TestStrips:
    def test_equal_and_weighted_strips(self) -> None:
        equal = st.strip("Q2", [APRIL, MAY, JUNE], contracts=2)
        prices = {A: D(70), M: D(71), J: D(72)}
        assert equal.average_price(prices) == D(71)
        assert equal.definition.strategy().structure is FuturesStructure.STRIP
        weighted = st.strip("SHAPED", [APRIL, MAY, JUNE], contracts=[1, 2, 3])
        with localcontext() as ctx:
            ctx.prec = 34  # the structure's stated precision
            expected = (D(70) + 2 * D(71) + 3 * D(72)) / 6
        assert weighted.average_price(prices) == expected
        assert weighted.definition.strategy().structure is FuturesStructure.MULTI_LEG
        payoff = weighted.to_payoff("S")
        assert weighted.definition.evaluate_payoff(payoff, prices).value == weighted.average_price(prices)
        with pytest.raises(FuturesError, match="consecutive"):
            st.strip("GAP", [APRIL, JUNE])

    def test_strip_follows_the_listing_cycle(self) -> None:
        sparse = st.strip("AJ", [APRIL, JUNE], listed=[JUNE, APRIL])  # May not listed
        assert [leg.instrument_id for leg in sparse.definition.legs] == [APRIL.instrument_id, JUNE.instrument_id]
        with pytest.raises(FuturesError, match="listing cycle"):
            st.strip("AJ", [APRIL, JUNE], listed=[APRIL, MAY, JUNE])
        with pytest.raises(FuturesError, match="not among the listed"):
            st.strip("AM", [APRIL, MAY], listed=[APRIL, JUNE])


class TestProcessingAndIntercommodity:
    def test_3_2_1_crack_converts_products_per_gallon_to_per_barrel(self) -> None:
        crack = st.crack_spread("321", crude=(BRENT, 3), products=[(RBOB, 2), (HEAT, 1)], buyer_buys="inputs",
                                source="illustrative: buy 3 crude, sell 2 gasoline and 1 distillate")
        d = crack.definition
        assert [(leg.leg_id, leg.contracts, leg.price_factor) for leg in d.legs] == [
            ("in1", 3, D(1)), ("out1", -2, D(42)), ("out2", -1, D(42))]
        prices = {B: D(80), str(RBOB.instrument_id): D("2.50"), str(HEAT.instrument_id): D("2.70")}
        assert d.value(prices) == 3 * D(80) - 2 * D("2.50") * 42 - D("2.70") * 42 == D("-83.40")
        assert d.quoted(prices) == D("27.80")  # products minus crude, per barrel of crude
        assert crack.to_payoff("C").evaluate(prices).value == D("83.40")  # outputs minus inputs, before the divisor
        assert d.strategy().structure is FuturesStructure.MULTI_LEG

    def test_spark_spread_is_fractional_for_analysis_and_whole_for_execution(self) -> None:
        spark = st.spark_spread("SPK", power=POWER, gas=GAS, heat_rate="7.5", heat_rate_source="plant spec",
                                buyer_buys="power", source="venue")
        prices = {str(POWER.instrument_id): D(60), str(GAS.instrument_id): D(4)}
        assert spark.definition.quoted(prices) == D(30)
        assert spark.to_payoff("S").evaluate(prices).value == D(30)
        assert not spark.definition.executable
        with pytest.raises(FuturesError, match="analysis only"):
            spark.definition.strategy()
        executable = st.spark_spread("SPK2", power=POWER, gas=GAS, heat_rate="7.5", heat_rate_source="plant spec",
                                     buyer_buys="power", source="venue", contracts=(4, 3))
        assert [leg.ratio for leg in executable.definition.strategy().legs] == [4, -3]

    def test_intercommodity_conversion_is_exact_or_supplied(self) -> None:
        wheat_corn = st.intercommodity_spread("WB", [(WHEAT_CENTS, 1), (BRENT, -1)], price_unit="bbl",
                                              buying_means="buy wheat, sell crude", source="analysis",
                                              factors={str(WHEAT_CENTS.instrument_id): (D("0.01"), "per bu as is")})
        assert wheat_corn.definition.legs[0].price_factor == D("0.01")
        with pytest.raises(FuturesError, match="physical factor"):
            st.intercommodity_spread("BAD", [(GAS, 1), (BRENT, -1)], price_unit="bbl", buying_means="x",
                                     source="y")
        gasoline_crude = st.intercommodity_spread("RB-B", [(RBOB, 1), (BRENT, -1)], price_unit="bbl",
                                                  buying_means="buy gasoline, sell crude", source="analysis")
        prices = {str(RBOB.instrument_id): D("2.50"), B: D(80)}
        assert gasoline_crude.definition.quoted(prices) == D(25)
        assert gasoline_crude.to_payoff("I").evaluate(prices).value == D(25)
        assert "42" in gasoline_crude.definition.legs[0].factor_source

    def test_legs_in_different_currencies_are_refused(self) -> None:
        eur = monthly(fc.cash_settled_product(
            product_id="EB", specification=spec("EB"), commodity=CommodityReference(commodity_id="BRENT"),
            market_reference=MARKET, economics=fu.ContractEconomics(contract_size=1000, size_unit="bbl",
                                                                    currency="EUR", quotation_unit="EUR/bbl",
                                                                    tick_size=D("0.01"))))
        with pytest.raises(FuturesError, match="different currencies"):
            st.intercommodity_spread("FX", [(eur, 1), (BRENT, -1)], price_unit="bbl", buying_means="x", source="y")
        with pytest.raises(FuturesError, match="state its FX"):
            st.intercommodity_spread("FX", [(eur, 1), (BRENT, -1)], price_unit="bbl", buying_means="x", source="y",
                                     settlement_currency="USD")

    def test_legs_in_another_currency_convert_at_a_stated_rate(self) -> None:
        eur = monthly(fc.cash_settled_product(
            product_id="EB", specification=spec("EB"), commodity=CommodityReference(commodity_id="BRENT"),
            market_reference=MARKET, economics=fu.ContractEconomics(contract_size=1000, size_unit="bbl",
                                                                    currency="EUR", quotation_unit="EUR/bbl",
                                                                    tick_size=D("0.01"))))
        e = str(eur.instrument_id)
        fixed = st.intercommodity_spread(
            "FX1", [(eur, 1), (BRENT, -1)], price_unit="bbl", buying_means="buy EUR Brent", source="analysis",
            settlement_currency="USD", fx={e: st.LegFx(rate=D("1.10"), source="contract FX clause 7")})
        prices = {e: D(70), B: D(80)}
        assert fixed.definition.currency == "USD"
        assert fixed.definition.quoted(prices) == D(-3)  # 70 EUR x 1.10 - 80 USD
        assert fixed.to_payoff("F").evaluate(prices).value == D(-3)
        floating = st.intercommodity_spread(
            "FX2", [(eur, 1), (BRENT, -1)], price_unit="bbl", buying_means="buy EUR Brent", source="analysis",
            settlement_currency="USD", fx={e: st.LegFx(reference="EURUSD", source="published fix")})
        assert floating.definition.quoted({**prices, "EURUSD": D("1.20")}) == D(4)
        with pytest.raises(FuturesError, match="EURUSD"):
            floating.definition.quoted(prices)
        with pytest.raises(FuturesError, match="not both"):
            st.LegFx(rate=D(1), reference="EURUSD", source="s").leg_fields() and st.StructureLeg(
                leg_id="x", instrument=eur, ratio=D(1), **st.LegFx(rate=D(1), reference="R", source="s").leg_fields())
        with pytest.raises(FuturesError, match="remove its FX"):
            st.intercommodity_spread("FX3", [(eur, 1), (BRENT, -1)], price_unit="bbl", buying_means="x",
                                     source="y", settlement_currency="USD",
                                     fx={e: st.LegFx(rate=D(1), source="s"), B: st.LegFx(rate=D(1), source="s")})

    def test_inexact_unit_factor_is_carried_at_precision_and_flagged(self) -> None:
        per_gallon = st.intercommodity_spread("RB-B-GAL", [(RBOB, 1), (BRENT, -1)], price_unit="gal",
                                              buying_means="buy gasoline, sell crude", source="analysis")
        d = per_gallon.definition
        crude = d.legs[1]
        assert not crude.factor_exact and not d.exact and "rounded to 34" in crude.factor_source
        assert d.legs[0].factor_exact
        value = d.quoted({str(RBOB.instrument_id): D("2.50"), B: D(84)})  # 2.50 - 84/42
        assert abs(value - D("0.50")) < D("1e-30")
        with pytest.raises(FuturesError, match="physical"):
            st.intercommodity_spread("BAD", [(GAS, 1), (BRENT, -1)], price_unit="bbl", buying_means="x",
                                     source="y")

    def test_payoff_per_quote_unit(self) -> None:
        crack = st.crack_spread("321", crude=(BRENT, 3), products=[(RBOB, 2), (HEAT, 1)], buyer_buys="inputs",
                                source="illustrative")
        prices = {B: D(80), str(RBOB.instrument_id): D("2.50"), str(HEAT.instrument_id): D("2.70")}
        assert crack.definition.quoted(prices) == D("27.80")
        per_barrel = crack.to_payoff("C", quantity=3000, strike=27, per_quote_unit=True)
        assert per_barrel.evaluate(prices).value == 3000 * (D("27.80") - 27)
        assert crack.to_payoff("U", quantity=3000, strike=81).evaluate(prices).value == D(7200)


class TestLocationAndQuality:
    def test_location_spread(self) -> None:
        def located(pid, location):  # physically delivered, so each states its delivery location
            return monthly(fu.FuturesProduct(
                product_id=pid, specification=spec(pid), commodity=CommodityReference(commodity_id="CRUDE"),
                market_reference=MARKET, economics=fu.ContractEconomics(contract_size=1000, size_unit="bbl",
                                                                        currency="USD", quotation_unit="USD/bbl",
                                                                        tick_size=D("0.01")),
                settlement_terms=fu.FuturesSettlementTerms(final_settlement="physical",
                                                           final_price=fu.FinalPriceTerms(source="exchange_settlement")),
                delivery_terms=fu.FuturesDeliveryTerms(delivery_style="single_window",
                                                       locations=(LocationReference(location_id=location),))))

        cushing, houston = located("CUS", "CUSHING"), located("HOU", "HOUSTON")
        spread = st.location_spread("LOC", houston, cushing, buyer_buys="first", source="venue", price_unit="bbl")
        prices = {str(houston.instrument_id): D("71.20"), str(cushing.instrument_id): D("70.00")}
        assert spread.definition.quoted(prices) == D("1.20")
        assert spread.to_payoff("L").evaluate(prices).value == D("1.20")
        with pytest.raises(FuturesError, match="different locations"):
            st.location_spread("SAME", cushing, located("CUS2", "CUSHING"), buyer_buys="first", source="venue",
                               price_unit="bbl")


class TestGeneralComposition:
    def test_every_structure_states_a_sign_convention_and_whole_contracts_to_execute(self) -> None:
        with pytest.raises(FuturesError, match="states source"):
            st.SignConvention(buying_means="buy A", quoted_as="A minus B", source="")
        legs = (st.StructureLeg(leg_id="a", instrument=BRENT, ratio=1),
                st.StructureLeg(leg_id="b", instrument=WTI, ratio=D("-1.5")))
        general = st.FuturesStructureDefinition(structure_id="G", kind="multi_leg", legs=legs, sign=st.SignConvention(
            buying_means="buy Brent, sell 1.5 WTI", quoted_as="Brent minus 1.5 x WTI", source="desk"))
        prices = {B: D(80), str(WTI.instrument_id): D(50)}
        assert general.value(prices) == D(5) and general.to_payoff("G").evaluate(prices).value == D(5)
        assert not general.executable
        with pytest.raises(FuturesError, match="price factor names its source"):
            st.StructureLeg(leg_id="x", instrument=RBOB, ratio=1, price_factor=42)
        with pytest.raises(FuturesError, match="same way"):
            st.StructureLeg(leg_id="x", instrument=BRENT, ratio=1, contracts=-1)
