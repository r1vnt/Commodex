"""Futures quotation: contract economics as the single source of size and multiplier, and price limits."""

from __future__ import annotations

import dataclasses
from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest

from commodex.core.calendar.lifecycle.enums import (
    LifecycleCompleteness,
    SettlementMethod,
)
from commodex.core.calendar.lifecycle.types import ContractLifecycle, ContractReference
from commodex.core.calendar.types import YearMonth
from commodex.instruments import futures as fu
from commodex.instruments.base.references import MarketReference
from commodex.instruments.futures import quotation as fq
from commodex.instruments.observables.types import CommodityReference
from commodex.instruments.specifications.types import SpecificationReference


def corn():
    return fq.ContractEconomics(contract_size=5000, size_unit="bu", currency="USD", quotation_unit="USc/bu",
                                quote_currency="USc", price_scale=D("0.01"), tick_size=D("0.25"))


class TestEconomics:
    def test_physical_size_and_monetary_multiplier_are_separate(self) -> None:
        economics = corn()
        assert economics.contract_size == 5000 and economics.multiplier == D("50.00")
        assert economics.tick_value == D("12.5000")  # 0.25 x 0.01 x 5,000
        assert economics.notional(D("450.25"), 2) == D("45025.0000")

    def test_engine_gets_major_currency_per_physical_unit(self) -> None:
        inputs = corn().engine_inputs(D("450.25"), 3)
        assert inputs.price == D("4.502500") and inputs.multiplier == 5000
        assert inputs.quantity == 15000 and inputs.amount == corn().notional(D("450.25"), 3)
        assert corn().quoted_price(inputs.price) == D("450.25")

    def test_quotation_unit_conversion_from_the_units_library(self) -> None:
        gallons = fq.ContractEconomics(contract_size=1000, size_unit="bbl", currency="USD", quotation_unit="USD/gal",
                                       quote_quantity_unit="gal", tick_size=D("0.0001"))
        assert gallons.unit_factor == 42 and gallons.quoted_size == 42000 and gallons.multiplier == 42000
        assert gallons.settlement_price(D("2.5")) == D("105.0")  # USD per barrel
        with pytest.raises(fu.FuturesValidationError, match="fixed conversion"):
            dataclasses.replace(gallons, unit_factor=D(40))

    def test_density_or_heat_content_must_be_stated(self) -> None:
        terms = {"contract_size": 1000, "size_unit": "bbl", "currency": "USD", "quotation_unit": "USD/t",
                 "quote_quantity_unit": "t", "tick_size": D("0.25")}
        with pytest.raises(fu.FuturesValidationError, match="density, heat content"):
            fq.ContractEconomics(**terms)
        with pytest.raises(fu.FuturesValidationError, match="contractual source"):
            fq.ContractEconomics(**terms, unit_factor=D("0.1364"))
        stated = fq.ContractEconomics(**terms, unit_factor=D("0.1364"),
                                      unit_factor_source="Rulebook 7.3: 7.33 bbl per tonne")
        assert stated.multiplier == D("136.4000") and stated.tick_value == D("34.100000")

    def test_currency_scale_is_consistent(self) -> None:
        with pytest.raises(fu.FuturesValidationError, match="needs no currency scale"):
            fq.ContractEconomics(contract_size=1000, size_unit="bbl", currency="USD", quotation_unit="USD/bbl",
                                 quote_currency="USD", price_scale=D("0.01"), tick_size=D("0.01"))
        with pytest.raises(fu.FuturesValidationError, match="multiplier 5000 does not equal"):
            dataclasses.replace(corn(), multiplier=D(5000))

    def test_maturity_size_rederives_the_multiplier(self) -> None:
        power = fq.ContractEconomics(contract_size=1, size_unit="MWh", currency="EUR", quotation_unit="EUR/MWh",
                                     tick_size=D("0.01")).with_contract_size(743)
        assert power.multiplier == 743 and power.tick_value == D("7.43")


class TestPriceLimits:
    def test_absolute_percentage_and_expanded_bands(self) -> None:
        limits = fq.FuturesPriceLimits(absolute_move=D("0.30"), fraction=D("0.07"), expansions=(D("0.45"), D("0.70")))
        assert limits.band(D("4.50")) == (D("4.20"), D("4.80"))
        assert limits.expansion_stage([False, True]) == 1
        assert limits.expansion_stage([True, True, True]) == 2  # capped at the last stage
        assert limits.expansion_stage([True, False]) == 0  # a session off the limit resets
        assert limits.band(D("4.50"), stage=2) == (D("3.80"), D("5.20"))
        factors = fq.FuturesPriceLimits(fraction=D("0.10"), expansion_factors=(D("1.5"),))
        assert factors.band(D(80), stage=1) == (D("68.000"), D("92.000"))
        with pytest.raises(fu.FuturesValidationError, match="not both"):
            fq.FuturesPriceLimits(absolute_move=1, expansions=(2,), expansion_factors=(D("1.5"),))

    def test_no_limit_and_temporary_overrides(self) -> None:
        assert fq.check_price(None, D(1000), D(10)).reason == "no price limit"
        wider = fq.FuturesPriceLimits(absolute_move=D(10))
        limits = fq.FuturesPriceLimits(absolute_move=D(5), overrides=(
            fq.LimitOverride(start=date(2027, 3, 1), end=date(2027, 3, 3), limits=wider, reason="volatility"),
            fq.LimitOverride(start=date(2027, 4, 1), end=date(2027, 4, 1), suspended=True, reason="expiry day")))
        assert not limits.check(D(108), D(100), on=date(2027, 2, 26))
        assert limits.check(D(108), D(100), on=date(2027, 3, 2)).high == D(110)
        assert limits.check(D(150), D(100), on=date(2027, 4, 1)).reason == "limits suspended"
        assert limits.check(D(150), D(100), spot_month=False).reason.startswith("150 is outside")
        with pytest.raises(fu.FuturesValidationError, match="overlap"):
            fq.FuturesPriceLimits(absolute_move=D(5), overrides=(
                fq.LimitOverride(start=date(2027, 3, 1), end=date(2027, 3, 5), limits=wider),
                fq.LimitOverride(start=date(2027, 3, 5), end=date(2027, 3, 6), suspended=True)))
        with pytest.raises(fu.FuturesValidationError, match="not both"):
            fq.LimitOverride(start=date(2027, 3, 1), end=date(2027, 3, 1))

    def test_limits_restrict_trading_not_settlement(self) -> None:
        limits = fq.FuturesPriceLimits(absolute_move=D(5), spot_month_exempt=True)
        assert limits.settlement_price(D(120), D(100)) == D(120)  # never capped unless the rule says so
        capped = dataclasses.replace(limits, caps_settlement=True)
        assert capped.settlement_price(D(120), D(100)) == D(105)
        assert limits.check(D(120), D(100), spot_month=True).reason == "spot month is exempt"

    def test_trade_checked_on_its_trade_date(self) -> None:
        march = fu.FuturesMaturity.monthly(2027, 3)
        lifecycle = ContractLifecycle(
            contract=ContractReference(contract_id="ZC-2027-03", product_id="ZC", tenor=YearMonth(2027, 3)),
            definition_version="1", events=(), windows=(), settlement_method=SettlementMethod.PHYSICAL, as_of=None,
            recorded_as_of=None, registry_hash="synthetic", completeness=LifecycleCompleteness.COMPLETE)
        limits = fq.FuturesPriceLimits(absolute_move=D(30), overrides=(
            fq.LimitOverride(start=date(2027, 1, 6), end=date(2027, 1, 6), suspended=True),))
        product = fu.FuturesProduct(
            product_id="ZC", specification=SpecificationReference(specification_id="SYNTHETIC.CORN"),
            commodity=CommodityReference(commodity_id="CORN"),
            market_reference=MarketReference(market_id="SYNTHETIC.CBOT", market_type="exchange"), economics=corn(),
            settlement_terms=fu.FuturesSettlementTerms(final_settlement="cash", final_price=fu.FinalPriceTerms(
                source="exchange_settlement")), price_limits=limits)
        contract = product.create_instrument(maturity=march, lifecycle=lifecycle)

        def trade(day):
            return fu.FuturesTrade(trade_id="T1", instrument=contract, account_id="A1", side="buy", contracts=1,
                                   price=D("490.00"), executed_at=datetime(2027, 1, day, 15, tzinfo=UTC),
                                   trade_date=date(2027, 1, day))

        assert not fq.check_trade(trade(5), D("450.00"))  # 40 cents above a 30 cent limit
        assert fq.check_trade(trade(6), D("450.00")).reason == "limits suspended"
