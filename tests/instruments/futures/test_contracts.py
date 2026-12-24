"""Futures contract variants: physical, cash-settled, average-price, differential, delivery-period,
daily-prompt and size variants, and the rule that references to other futures are pinned."""

from __future__ import annotations

import dataclasses
from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest

from commodex.core.calendar.cycles.irregular import LMEPromptConfig
from commodex.core.calendar.lifecycle.enums import (
    ContractEventType,
    EventApplicability,
    EventResolutionStatus,
    LifecycleCompleteness,
    SettlementMethod,
)
from commodex.core.calendar.lifecycle.types import (
    ContractEvent,
    ContractLifecycle,
    ContractReference,
)
from commodex.core.calendar.prompts.enums import LMEPromptType
from commodex.core.calendar.types import YearMonth
from commodex.instruments import futures as fu
from commodex.instruments.base.references import (
    BenchmarkReference,
    LocationReference,
    MarketReference,
)
from commodex.instruments.futures import contracts as fc
from commodex.instruments.observables.types import CommodityReference
from commodex.instruments.specifications.types import SpecificationReference

MARKET = MarketReference(market_id="SYNTHETIC.EXCHANGE", market_type="exchange")
COMMON = {"market_reference": MARKET}
CORN_EVENTS = {"FTD": date(2025, 12, 15), "FND": date(2027, 2, 26), "LTD": date(2027, 3, 12),
               "FSD": date(2027, 3, 12)}


def lifecycle(product="ZC", contract="ZC-2027-03", **events) -> ContractLifecycle:
    """A synthetic lifecycle dating the given events (the tenor is immaterial to these tests)."""
    def event(kind, day):
        return ContractEvent(contract_id=contract, event_type=ContractEventType(kind), occurrence_index=0,
                             value=day, applicability=EventApplicability.REQUIRED,
                             status=EventResolutionStatus.CONFIRMED, rule_id=f"rule.{kind}", rule_version="1")

    return ContractLifecycle(
        contract=ContractReference(contract_id=contract, product_id=product, tenor=YearMonth(2027, 3)),
        definition_version="1", events=tuple(event(k, d) for k, d in events.items()), windows=(),
        settlement_method=SettlementMethod.PHYSICAL, as_of=None, recorded_as_of=None,
        registry_hash="synthetic", completeness=LifecycleCompleteness.COMPLETE)


def corn_economics():
    return fu.ContractEconomics(contract_size=5000, size_unit="bu", currency="USD", quotation_unit="USc/bu",
                                price_scale=D("0.01"), tick_size=D("0.25"))


def corn_product(**changes):
    terms = {
        "product_id": "ZC", "specification": SpecificationReference(specification_id="SYNTHETIC.CORN"),
        "commodity": CommodityReference(commodity_id="CORN"), "market_reference": MARKET,
        "economics": corn_economics(),
        "settlement_terms": fu.FuturesSettlementTerms(
            final_settlement="physical", final_price=fu.FinalPriceTerms(source="exchange_settlement")),
        "delivery_terms": fu.FuturesDeliveryTerms(delivery_style="single_window",
                                               locations=(LocationReference(location_id="SYNTHETIC.ILLINOIS"),)),
    }
    return fu.FuturesProduct(**{**terms, **changes})


def spec(name):
    return SpecificationReference(specification_id=f"SYNTHETIC.{name}")


def crude_economics(size=1000, size_class="standard"):
    return fu.ContractEconomics(contract_size=size, size_unit="bbl", currency="USD", quotation_unit="USD/bbl",
                                tick_size=D("0.01"), size_class=size_class)


def wti_product():
    return fc.physical_product(
        product_id="CL", specification=spec("WTI"), commodity=CommodityReference(commodity_id="WTI"),
        economics=crude_economics(), assignment_method="pro_rata",
        delivery_terms=fu.FuturesDeliveryTerms(delivery_style="single_window",
                                               locations=(LocationReference(location_id="SYNTHETIC.CUSHING"),)),
        **COMMON)


def listed(product, maturity, contract=None, **events):
    contract = contract or f"{product.product_id}-{maturity.name}"
    return product.create_instrument(maturity=maturity, lifecycle=lifecycle(product=str(product.product_id),
                                                                            contract=contract, **events))


def wti(month, ltd):
    return listed(wti_product(), fu.FuturesMaturity.monthly(2027, month), LTD=ltd, FSD=ltd)


class TestPhysical:
    def test_tender_and_assignment_rules(self) -> None:
        corn = corn_product(variants=(fc.PhysicalDeliveryRules(assignment_method="oldest_long", delivery_unit=1),))
        march = corn.create_instrument(maturity=fu.FuturesMaturity.monthly(2027, 3),
                                       lifecycle=lifecycle(contract="ZC-2027-03", **CORN_EVENTS))
        rules = march.variant("physical")
        assert rules.tendering_side(march) == "seller"
        # The lifecycle does not date the intention and assignment days yet: reported, not invalid.
        assert rules.missing_notices(march) == (ContractEventType.DEL_INTENT, ContractEventType.DEL_ASSIGN)
        assert fc.PhysicalDeliveryRules(assignment_method="pro_rata", delivery_unit=5).delivery_units(15) == 3
        with pytest.raises(fu.InvalidFuturesQuantityError, match="whole delivery units"):
            fc.PhysicalDeliveryRules(assignment_method="pro_rata", delivery_unit=5).delivery_units(12)

    def test_assignment_cannot_precede_intention(self) -> None:
        corn = corn_product(variants=(fc.PhysicalDeliveryRules(assignment_method="pro_rata"),))
        with pytest.raises(fu.InvalidFuturesContractError, match="falls before"):
            corn.create_instrument(maturity=fu.FuturesMaturity.monthly(2027, 3), lifecycle=lifecycle(
                contract="ZC-2027-03", LTD=date(2027, 3, 12), DEL_INTENT=date(2027, 3, 1),
                DEL_ASSIGN=date(2027, 2, 27)))

    def test_physical_rules_need_a_deliverable_contract(self) -> None:
        cash = fu.FuturesSettlementTerms(final_settlement="cash",
                                         final_price=fu.FinalPriceTerms(source="exchange_settlement"))
        with pytest.raises(fu.InvalidFuturesContractError, match="physical or elective"):
            corn_product(settlement_terms=cash, delivery_terms=None,
                         variants=(fc.PhysicalDeliveryRules(assignment_method="pro_rata"),))
        with pytest.raises(fu.FuturesValidationError, match="cannot also be cash_settled"):
            corn_product(variants=(fc.PhysicalDeliveryRules(assignment_method="pro_rata"),
                                   fc.CashSettlementRules()))


class TestPinnedReferences:
    def test_relative_references_are_refused(self) -> None:
        for bad in ("CL1", "CL-front", "nearby", "BRN-M1", "2nd-month"):
            with pytest.raises(fu.FuturesValidationError):
                fu.PinnedFuturesReference(instrument_id=bad, product_id="CL", maturity="2027-03")
        with pytest.raises(fu.FuturesValidationError, match="dated contract"):
            fu.PinnedFuturesReference(instrument_id="CL-X", product_id="CL", maturity="prompt")
        with pytest.raises(fu.FuturesValidationError, match="chain position"):
            fu.PinnedFuturesReference(instrument_id="CL-2027-03", product_id="CL", maturity="front")

    def test_cash_settled_contract_pins_the_same_month_reference(self) -> None:
        mini = fc.cash_settled_product(product_id="QM", specification=spec("WTI.MINI"),
                                       commodity=CommodityReference(commodity_id="WTI"),
                                       economics=crude_economics(500, "mini"), reference_product="CL", **COMMON)
        may = listed(mini, fu.FuturesMaturity.monthly(2027, 5), LTD=date(2027, 4, 20))
        pin = may.variant("cash_settled").settles_against
        assert (pin.instrument_id, pin.maturity, pin.contract_month) == ("CL-2027-05", "2027-05", may.maturity.contract_month)
        assert pin.price is fu.PinnedPrice.FINAL_SETTLEMENT
        # The pin is part of the contract: it is the May contract even when June is at the front.
        assert dataclasses.replace(may).variant("cash_settled").settles_against == pin

    def test_pins_are_per_maturity_and_must_match(self) -> None:
        march, may = wti(3, date(2027, 2, 19)), wti(5, date(2027, 4, 20))
        rules = fc.CashSettlementRules(reference_product="CL")
        with pytest.raises(fu.InvalidFuturesContractError, match="every maturity"):
            fu.FuturesProduct(
                product_id="QM", specification=spec("M"), commodity=CommodityReference(commodity_id="WTI"),
                economics=crude_economics(500, "mini"), market_reference=MARKET,
                settlement_terms=fu.FuturesSettlementTerms(
                    final_settlement="cash", final_price=fu.FinalPriceTerms(source="exchange_settlement")),
                variants=(rules.pinned_to(march),))
        mini = fc.cash_settled_product(product_id="QM", specification=spec("M"),
                                       commodity=CommodityReference(commodity_id="WTI"),
                                       economics=crude_economics(500, "mini"), reference_product="CL", **COMMON)
        # An explicit pin to the wrong month is refused.
        with pytest.raises(fu.InvalidFuturesContractError, match="different contract month"):
            mini.create_instrument(maturity=fu.FuturesMaturity.monthly(2027, 3), variants=(rules.pinned_to(may),),
                                   lifecycle=lifecycle(product="QM", contract="QM-2027-03", LTD=date(2027, 2, 19)))
        ok = mini.create_instrument(maturity=fu.FuturesMaturity.monthly(2027, 3), variants=(rules.pinned_to(march),),
                                    lifecycle=lifecycle(product="QM", contract="QM-2027-03", LTD=date(2027, 2, 19)))
        assert ok.variant("cash_settled").settles_against.matches(march)

    def test_listed_contract_without_its_pin_is_refused(self) -> None:
        with pytest.raises(fu.InvalidFuturesContractError, match="pin the listed contract"):
            fu.FuturesInstrument(
                instrument_id="QM-2027-03", product_id="QM", specification=spec("M"),
                commodity=CommodityReference(commodity_id="WTI"), market_reference=MARKET,
                maturity=fu.FuturesMaturity.monthly(2027, 3), economics=crude_economics(500, "mini"),
                settlement_terms=fu.FuturesSettlementTerms(
                    final_settlement="cash", final_price=fu.FinalPriceTerms(source="exchange_settlement")),
                lifecycle=lifecycle(product="QM", contract="QM-2027-03"),
                variants=(fc.CashSettlementRules(reference_product="CL"),))


def average_product(**kw):
    return fc.average_price_product(product_id="BAV", specification=spec("BRENT.AVG"),
                                    commodity=CommodityReference(commodity_id="BRENT"),
                                    economics=crude_economics(), **COMMON, **kw)


class TestAveragePrice:
    def test_window_follows_the_maturity_and_partial_is_not_final(self) -> None:
        product = average_product(observable_id="SYNTHETIC.BRENT.ASSESSMENT", precision=2)
        feb = listed(product, fu.FuturesMaturity.monthly(2027, 2), FSD=date(2027, 3, 1))
        final = feb.settlement_terms.final_price
        assert (final.window_start, final.window_end) == (date(2027, 2, 1), date(2027, 2, 28))
        rules = feb.variant("average_price")
        days = rules.fixing_days(feb)
        assert len(days) == 20 and days[0] == date(2027, 2, 1)  # weekdays of February 2027
        prices = {d: D("80.00") + i for i, d in enumerate(days[:5])}
        partial = rules.average(feb, prices)
        assert partial.value == D("82.00") and not partial.complete and len(partial.missing) == 15
        with pytest.raises(fu.InvalidFuturesPriceError, match="partial average is not final"):
            _ = partial.final_price
        full = rules.average(feb, {d: D(80) + D(i) / 3 for i, d in enumerate(days)})
        assert full.complete and full.final_price == D("83.17")  # rounded to 2 places only when complete
        with pytest.raises(fu.FuturesValidationError, match="not a fixing day"):
            rules.average(feb, {date(2027, 2, 6): D(1)})  # a Saturday
        with pytest.raises(fu.InvalidFuturesContractError, match="before the averaging window ends"):
            listed(product, fu.FuturesMaturity.monthly(2027, 2), FSD=date(2027, 2, 20))

    def test_front_month_schedule_is_pinned_per_day(self) -> None:
        march, april = wti(3, date(2027, 2, 19)), wti(4, date(2027, 3, 22))
        days = [date(2027, 2, d) for d in (16, 17, 18, 19, 22, 23)]
        fixings = fc.front_month_fixings(days, [april, march])
        assert [f.future.instrument_id for f in fixings] == ["CL-2027-03"] * 4 + ["CL-2027-04"] * 2
        early = fc.front_month_fixings(days, [march, april], roll_before_expiry=1)
        assert [f.future.instrument_id for f in early] == ["CL-2027-03"] * 3 + ["CL-2027-04"] * 3
        product = average_product(reference_product="CL")
        with pytest.raises(fu.InvalidFuturesContractError, match="front_month_fixings"):
            listed(product, fu.FuturesMaturity.monthly(2027, 2))
        rules = dataclasses.replace(product.variant("average_price"), fixings=fc.front_month_fixings(
            [date(2027, 2, d) for d in (1, 2, 3)], [march]))
        feb = product.create_instrument(maturity=fu.FuturesMaturity.monthly(2027, 2), variants=(rules,),
                                        lifecycle=lifecycle(product="BAV", contract="BAV-2027-02"))
        assert feb.variant("average_price").fixing_days(feb) == (date(2027, 2, 1), date(2027, 2, 2), date(2027, 2, 3))
        with pytest.raises(fu.FuturesValidationError, match="front month"):
            fc.front_month_fixings([date(2027, 3, 25)], [march, april])


class TestDifferential:
    def test_negative_prices_allowed_and_benchmark_pinned(self) -> None:
        product = fc.differential_product(
            product_id="WTM", specification=spec("MIDLAND.DIFF"), commodity=CommodityReference(commodity_id="WTI"),
            economics=crude_economics(), basis="location", benchmark_product="CL",
            final_price=fu.FinalPriceTerms(source="period_average", observable_id="SYNTHETIC.MIDLAND.DIFF"),
            price_limits=fu.FuturesPriceLimits(absolute_move=D(5)), **COMMON)
        march = listed(product, fu.FuturesMaturity.monthly(2027, 3))
        assert march.variant("differential").benchmark_future.instrument_id == "CL-2027-03"
        deal = fu.FuturesTrade(trade_id="T1", instrument=march, account_id="A", side="buy", contracts=2,
                               price=D("-0.35"), executed_at=datetime(2027, 2, 1, 15, tzinfo=UTC))
        assert deal.notional == D("-700.00")
        assert fc.DifferentialRules.outright_price(D("-0.35"), D("72.10")) == D("71.75")
        assert fc.DifferentialRules.differential(D("71.75"), D("72.10")) == D("-0.35")
        with pytest.raises(fu.InvalidFuturesContractError, match="allows negative prices"):
            dataclasses.replace(product, price_limits=fu.FuturesPriceLimits(absolute_move=D(5), floor=D(0)))

    def test_one_benchmark(self) -> None:
        with pytest.raises(fu.FuturesValidationError, match="one benchmark"):
            fc.DifferentialRules(basis="grade", benchmark=BenchmarkReference(benchmark_id="SYNTHETIC.IDX"),
                                 benchmark_product="CL")


def power_product(shape=None):
    rules = fc.DeliveryPeriodRules(rate=1, rate_unit="MW", interval="hour", quantity_unit="MWh",
                                   timezone="Europe/Berlin", **({"shape": shape} if shape else {}))
    return fc.delivery_period_product(
        product_id="DEB", specification=spec("POWER.DE.BASE"), commodity=CommodityReference(commodity_id="POWER.DE"),
        economics=fu.ContractEconomics(contract_size=1, size_unit="MWh", currency="EUR", quotation_unit="EUR/MWh",
                                       tick_size=D("0.01")),
        settlement_terms=fu.FuturesSettlementTerms(
            final_settlement="cash", final_price=fu.FinalPriceTerms(source="exchange_settlement")),
        rules=rules, **COMMON)


class TestDeliveryPeriod:
    def test_power_month_counts_its_own_hours(self) -> None:
        product = power_product()
        march = listed(product, fu.FuturesMaturity.monthly(2027, 3))
        october = listed(product, fu.FuturesMaturity.monthly(2027, 10))
        assert march.economics.contract_size == 743  # clocks go forward on 28 March
        assert october.economics.contract_size == 745  # and back on 31 October
        assert march.economics.tick_value == D("7.43")
        with pytest.raises(fu.InvalidFuturesContractError, match="delivers 743 MWh"):
            dataclasses.replace(march, economics=dataclasses.replace(october.economics))

    def test_peak_shape_is_supplied_by_the_market(self) -> None:
        peak = fc.DeliveryShape(name="synthetic-peak", hours=range(8, 20), weekdays=range(5))
        march = listed(power_product(peak), fu.FuturesMaturity.monthly(2027, 3))
        assert march.economics.contract_size == 23 * 12  # 23 weekdays x 12 hours

    def test_gas_day_rate_and_full_period_delivery(self) -> None:
        rules = fc.DeliveryPeriodRules(rate=1000, rate_unit="therm/day", interval="day", quantity_unit="therm",
                                       timezone="Europe/London", day_start_hour=6)
        product = fc.delivery_period_product(
            product_id="NBP", specification=spec("GAS.NBP"), commodity=CommodityReference(commodity_id="GAS.NBP"),
            economics=fu.ContractEconomics(contract_size=1000, size_unit="therm", currency="GBP",
                                           quotation_unit="GBp/therm", price_scale=D("0.01"), tick_size=D("0.01")),
            settlement_terms=fu.FuturesSettlementTerms(
                final_settlement="physical", final_price=fu.FinalPriceTerms(source="exchange_settlement")),
            delivery_terms=fu.FuturesDeliveryTerms(delivery_style="full_period",
                                                   locations=(LocationReference(location_id="SYNTHETIC.NBP"),)),
            rules=rules, **COMMON)
        feb = listed(product, fu.FuturesMaturity.monthly(2027, 2))
        assert feb.economics.contract_size == 28000
        assert (feb.delivery_terms.delivery_start, feb.delivery_terms.delivery_end) == (date(2027, 2, 1),
                                                                                          date(2027, 2, 28))
        with pytest.raises(fu.FuturesValidationError, match="whole days"):
            fc.DeliveryPeriodRules(rate=1, rate_unit="x", interval="day", quantity_unit="x", timezone="UTC",
                                   shape=fc.DeliveryShape(name="p", hours=range(8, 20)))


def aluminium_product(config=None):
    return fc.daily_prompt_product(
        product_id="AH", specification=spec("ALUMINIUM"), commodity=CommodityReference(commodity_id="ALUMINIUM"),
        economics=fu.ContractEconomics(contract_size=25, size_unit="t", currency="USD", quotation_unit="USD/t",
                                       tick_size=D("0.5")),
        settlement_terms=fu.FuturesSettlementTerms(
            final_settlement="physical", final_price=fu.FinalPriceTerms(source="exchange_settlement")),
        delivery_terms=fu.FuturesDeliveryTerms(delivery_style="warrant_transfer", warrant_system="SYNTHETIC.LMEWORD",
                                               locations=(LocationReference(location_id="SYNTHETIC.WAREHOUSE"),)),
        prompt_config=config, **COMMON)


class TestDailyPrompt:
    def test_each_prompt_date_is_its_own_contract(self) -> None:
        product = aluminium_product(LMEPromptConfig(product_id="AH"))
        prompt = listed(product, fc.prompt_maturity(date(2027, 3, 17)), LTD=date(2027, 3, 15))
        assert prompt.instrument_id == "AH-2027-03-17"
        assert (prompt.delivery_terms.delivery_start, prompt.delivery_terms.delivery_end) == (date(2027, 3, 17),) * 2
        rules = prompt.variant("daily_prompt")
        assert rules.prompt_type(prompt, date(2027, 3, 1)) is LMEPromptType.DAILY
        with pytest.raises(fu.InvalidFuturesContractError, match="on or before the prompt date"):
            listed(product, fc.prompt_maturity(date(2027, 3, 17)), LTD=date(2027, 3, 18))
        with pytest.raises(fu.InvalidFuturesContractError, match="daily-prompt maturities"):
            fu.FuturesProduct(**{**{f.name: getattr(product, f.name) for f in dataclasses.fields(product)},
                                 "maturity_type": "monthly"})

    def test_prompt_band_needs_configuration(self) -> None:
        prompt = listed(aluminium_product(), fc.prompt_maturity(date(2027, 3, 17)))
        with pytest.raises(fu.InvalidFuturesContractError, match="no prompt configuration"):
            prompt.variant("daily_prompt").prompt_type(prompt, date(2027, 3, 1))


class TestSizeVariants:
    def test_micro_contract_settles_against_its_parent(self) -> None:
        micro = fc.size_variant_of(wti_product(), product_id="MCL", ratio=D("0.1"), size_class="micro",
                                   specification=spec("WTI.MICRO"))
        assert micro.economics.contract_size == 100 and micro.economics.tick_value == D("1.00")
        june = listed(micro, fu.FuturesMaturity.monthly(2027, 6), LTD=date(2027, 5, 19))
        assert june.settlement_terms.final_settlement is fu.FinalSettlementStyle.CASH
        assert june.delivery_terms is None
        assert june.variant("cash_settled").settles_against.instrument_id == "CL-2027-06"
        rules = june.variant("size_variant")
        assert rules.standard_equivalent(25) == D("2.5")
        assert rules.variant_contracts_for(3) == 30

    def test_declared_ratio_is_checked(self) -> None:
        rules = fc.SizeVariantRules(parent_product="CL", ratio=D("0.1"), parent_contract_size=1000,
                                    parent_size_unit="bbl")
        with pytest.raises(fu.InvalidFuturesContractError, match="is not 0.1"):
            fc.cash_settled_product(product_id="MCL", specification=spec("M"), commodity=CommodityReference(
                commodity_id="WTI"), economics=crude_economics(500, "micro"), reference_product="CL",
                extra_variants=(rules,), **COMMON)
        with pytest.raises(fu.InvalidFuturesContractError, match="mini or micro"):
            fc.cash_settled_product(product_id="MCL", specification=spec("M"), commodity=CommodityReference(
                commodity_id="WTI"), economics=crude_economics(100), reference_product="CL",
                extra_variants=(rules,), **COMMON)
        with pytest.raises(fu.FuturesValidationError, match="ratio below 1"):
            fc.SizeVariantRules(parent_product="CL", ratio=2, parent_contract_size=1000, parent_size_unit="bbl")
        with pytest.raises(fu.InvalidFuturesQuantityError, match="whole number of variant"):
            fc.SizeVariantRules(parent_product="CL", ratio=D("0.3"), parent_contract_size=1000,
                                parent_size_unit="bbl").variant_contracts_for(1)

    def test_physical_mini_keeps_the_parents_delivery(self) -> None:
        corn = corn_product()
        mini = fc.size_variant_of(corn, product_id="XC", ratio=D("0.2"), size_class="mini",
                                  specification=spec("CORN.MINI"), settle_against_parent=False)
        assert mini.economics.contract_size == 1000 and mini.delivery_terms == corn.delivery_terms
        assert mini.economics.point_value == corn_economics().point_value * D("0.2")


def test_variants_that_cannot_combine() -> None:
    with pytest.raises(fu.FuturesValidationError, match="cannot also be daily_prompt"):
        fc.delivery_period_product(
            product_id="X", specification=spec("X"), commodity=CommodityReference(commodity_id="X"),
            economics=fu.ContractEconomics(contract_size=1, size_unit="MWh", currency="EUR", quotation_unit="EUR/MWh",
                                           tick_size=D("0.01")),
            settlement_terms=fu.FuturesSettlementTerms(
                final_settlement="cash", final_price=fu.FinalPriceTerms(source="exchange_settlement")),
            rules=fc.DeliveryPeriodRules(rate=1, rate_unit="MW", interval="hour", quantity_unit="MWh",
                                         timezone="UTC"),
            extra_variants=(fc.DailyPromptRules(),), **COMMON)
