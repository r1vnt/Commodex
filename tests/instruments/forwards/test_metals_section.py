"""Section 15: metals and mineral forwards."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest

from commodex.core.units import Q_
from commodex.instruments.forwards import (
    CommodityReference,
    ForwardDeliveryTerms,
    ForwardInstrument,
    ForwardQuantityTerms,
    ForwardSettlementTerms,
    ForwardValidationError,
    SpecificationReference,
)
from commodex.instruments.forwards import contracts as c
from commodex.instruments.forwards import metals as m
from commodex.instruments.forwards import pricing as p
from commodex.instruments.forwards.commodity import QualityLimit
from commodex.instruments.forwards.exceptions import MissingForwardInputError
from commodex.instruments.forwards.flexibility.rights import ChoiceElection, ChoiceRight
from commodex.instruments.forwards.quantities import QuantityAmount
from commodex.instruments.observables.types import ObservableReference, ObservationKey

TRADE = date(2026, 11, 2)


def at(*args) -> datetime:
    return datetime(*args, tzinfo=UTC)


def q(value, unit) -> QuantityAmount:
    return QuantityAmount(value, unit)


def instrument(*, commodity="CU", quantity=100, unit="tonne", price=8000, quote="USD/tonne", method="physical"):
    terms = p.fixed_price(price, currency=quote.split("/")[0], quotation_unit=quote)
    return ForwardInstrument(
        instrument_id="M", commodity=CommodityReference(commodity_id=commodity),
        specification=SpecificationReference(specification_id=f"{commodity}-SPEC"), trade_date=TRADE,
        quantity_terms=ForwardQuantityTerms(quantity=quantity, unit=unit), pricing_terms=terms,
        delivery_terms=ForwardDeliveryTerms(delivery_start=date(2027, 3, 1), delivery_end=date(2027, 3, 31)),
        settlement_terms=ForwardSettlementTerms(settlement_method=method, settlement_currency=terms.currency),
        maturity_date=date(2027, 3, 31),
    )


def physical(**terms):
    return c.deliverable(instrument(**terms), direction="buy")


def assay(stage="final", cu=".25"):
    return m.ConcentrateAssay(
        assay_id=f"LAB-{stage}", lot_id="LOT", stage=stage, moisture_fraction="0.1",
        composition=m.ElementComposition({"Cu": D(cu), "Ag": D(".001"), "As": D(".007")}),
    )


def concentrate(**extra):
    return m.ConcentrateForward(
        contract=physical(commodity="CU-CONC"), treatment_charge_per_dry_tonne=10,
        components=(
            m.PayableComponent(component="Cu", payable_fraction=".96", refining_charge_per_payable_tonne=50),
            m.PayableComponent(component="Ag", payable_fraction=".8", refining_charge_per_payable_tonne=1000),
        ),
        impurity_penalties=(m.ImpurityPenalty("As", D(".005"), Q_(D(5), "USD/tonne")),), **extra,
    )


PRICES = {"Cu": Q_(D(8000), "USD/tonne"), "Ag": Q_(D(500), "USD/kg")}


class WeekdayCalendar:
    def is_business_day(self, day):
        return day.weekday() < 5


# --------------------------------------------------------------------------- 15.3 concentrates


class TestConcentrates:
    def test_settlement_formula(self) -> None:
        record = concentrate().settle(assay(), wet_tonnes=100, prices=PRICES)
        assert record.dry_tonnes == 90
        assert record.payable_kg == {"Cu": 21600, "Ag": 72}
        assert record.gross_value.amount == 208800
        # TC 900 + Cu RC 1080 + Ag RC 72 + As penalty 90.
        assert record.deductions.amount == 2142
        assert record.net_value.amount == 206658

    def test_by_product_credit(self) -> None:
        forward = concentrate(by_products=frozenset({"Ag"}))
        record = forward.settle(assay(), wet_tonnes=100, prices=PRICES)
        assert forward.by_product_credits(record).amount == 36000
        with pytest.raises(ForwardValidationError):
            concentrate(by_products=frozenset({"Cu", "Ag"}))

    def test_missing_price_and_assay(self) -> None:
        with pytest.raises(MissingForwardInputError):
            concentrate().settle(assay(), wet_tonnes=100, prices={"Cu": PRICES["Cu"]})
        bare = m.ConcentrateAssay(assay_id="A", lot_id="LOT", stage="final", moisture_fraction="0.1",
                                  composition=m.ElementComposition({"Cu": D(".25")}))
        with pytest.raises(MissingForwardInputError):
            concentrate().settle(bare, wet_tonnes=100, prices=PRICES)

    def test_provisional_then_final_invoice(self) -> None:
        forward = concentrate(provisional_fraction=D(".9"))
        provisional = forward.provisional_invoice(assay("provisional"), wet_tonnes=100, prices=PRICES)
        assert provisional.amount.amount == D("185992.2")
        final = forward.final_invoice(assay("final"), wet_tonnes=100, prices=PRICES, provisional=provisional)
        assert final.amount.amount == 206658
        assert final.amount_due.amount == D("20665.8")
        assert final.supersedes is provisional
        with pytest.raises(ForwardValidationError):
            forward.provisional_invoice(assay("final"), wet_tonnes=100, prices=PRICES)

    def test_tranches_and_quotation_period(self) -> None:
        right = ChoiceRight("QP", "BUYER", ("M", "M+1", "M+2"), at(2027, 2, 15), default="M+1")
        forward = concentrate(quotation_period=right, tranches=(
            m.PricingTranche(tranche_id="T1", component="Cu", share=D(".5")),
            m.PricingTranche(tranche_id="T2", component="Cu", share=D(".5"), quotation_period="M+2"),
        ))
        price = forward.component_price("Cu", {"T1": Q_(D(8000), "USD/tonne"), "T2": Q_(D(9000), "USD/tonne")})
        assert price.magnitude == 8500
        with pytest.raises(MissingForwardInputError):
            forward.component_price("Cu", {"T1": Q_(D(8000), "USD/tonne")})
        assert forward.elected_quotation_period((), as_of=at(2027, 2, 1)) is None
        assert forward.elected_quotation_period((), as_of=at(2027, 3, 1)) == "M+1"
        election = ChoiceElection("E1", "QP", "BUYER", at(2027, 2, 1), "M+2")
        assert forward.elected_quotation_period((election,), as_of=at(2027, 3, 1)) == "M+2"
        assert m.quotation_month(2027, 12, "M+2") == (2028, 2)
        with pytest.raises(ForwardValidationError):
            concentrate(tranches=(m.PricingTranche(tranche_id="T1", component="Cu", share=D(".6")),))

    def test_concentrate_must_be_physical(self) -> None:
        cash = c.cash_settled(instrument(commodity="CU-CONC", method="cash"),
                              reference=p.indexed_price(c.PriceFixing(name="LME", reference=ObservableReference(
                                  observable_id="LME"), key=ObservationKey(observation_date=date(2027, 3, 31))),
                                  currency="USD", quotation_unit="USD/tonne"),
                              direction="buy")
        with pytest.raises(ForwardValidationError):
            m.ConcentrateForward(contract=cash, components=(
                m.PayableComponent(component="Cu", payable_fraction=".96"),))


# --------------------------------------------------------------------------- 15.2 precious metals


def bar(bar_id="BAR", weight=400, fineness=".995"):
    return m.BullionBar(bar_id=bar_id, gross_weight=m.MetalMass(weight, "troy_ounce"),
                        assay=m.BullionAssay(name="LAB", primary_metal="Au", fineness=D(fineness),
                                             payable_factor=1))


class TestPreciousMetals:
    def gold(self, **extra):
        terms = {"metal": "Au", "account_type": "allocated",
                 "bar_specification": m.BarSpecification(bar_type="large", minimum_fineness=D(".995"),
                                                         minimum_gross=q(350, "troy_ounce"),
                                                         maximum_gross=q(430, "troy_ounce"),
                                                         approved_refiners=frozenset({"R1"}))}
        terms.update(extra)
        return m.PreciousMetalForward(
            contract=physical(commodity="GOLD", quantity=800, unit="troy_ounce", price=2000,
                              quote="USD/troy_ounce"), **terms)

    def test_allocated_bars_and_fine_weight(self) -> None:
        forward = self.gold()
        bars = (bar("B1"), bar("B2", fineness=".9999"))
        assert forward.check_bars(bars, refiners={"B1": "R1", "B2": "R1"}) == {}
        problems = forward.check_bars((bar("B3", weight=300, fineness=".99"),), refiners={"B3": "X"})
        assert len(problems["B3"]) >= 2
        assert forward.fine_weight(bars).magnitude == D(398) + D("399.96")

    def test_location_differential_consideration(self) -> None:
        delivery = m.MetalDeliveryTerms(kind="exact_date", prompt_dates=(date(2027, 3, 17),),
                                        locations=frozenset({"LDN", "ZRH"}), differentials={"ZRH": D("1.5")})
        forward = self.gold(delivery=delivery)
        assert forward.consideration(q(100, "troy_ounce"), 2000, location="ZRH").amount == 200150
        assert forward.consideration(q(100, "troy_ounce"), 2000, location="LDN").amount == 200000
        with pytest.raises(ForwardValidationError):
            forward.consideration(q(100, "troy_ounce"), 2000, location="NYC")

    def test_account_rules(self) -> None:
        with pytest.raises(ForwardValidationError):
            self.gold(account_type="unallocated")
        unallocated = self.gold(account_type="unallocated", bar_specification=None,
                                account_reference="ACC-1", financing_reference="FIN-9")
        with pytest.raises(ForwardValidationError):
            unallocated.check_bars((bar(),))
        with pytest.raises(ForwardValidationError):
            self.gold(bar_specification=None)


# --------------------------------------------------------------------------- 15.4 delivery dates


class TestDeliveryDates:
    def test_monthly_prompts_follow_agreed_day(self) -> None:
        dates = m.monthly_prompt_dates(2027, 1, 3, day=31, calendar=WeekdayCalendar())
        # 31 Jan 2027 is a Sunday -> 1 Feb; 28 Feb is a Sunday -> 1 Mar; 31 Mar is a Wednesday.
        assert dates == (date(2027, 2, 1), date(2027, 3, 1), date(2027, 3, 31))
        assert m.monthly_prompt_dates(2027, 2, 1, day=30) == (date(2027, 2, 28),)

    def test_irregular_and_exact(self) -> None:
        m.MetalDeliveryTerms(kind="irregular", prompt_dates=(date(2027, 1, 5), date(2027, 4, 19)))
        with pytest.raises(ForwardValidationError):
            m.MetalDeliveryTerms(kind="exact_date", prompt_dates=(date(2027, 1, 5), date(2027, 2, 5)))
        with pytest.raises(ForwardValidationError):
            m.MetalDeliveryTerms(kind="irregular", prompt_dates=(date(2027, 4, 19), date(2027, 1, 5)))

    def test_postponement_only_under_rule(self) -> None:
        prompt = date(2027, 3, 17)
        rule = m.PostponementRule(requested_by=frozenset({"BUYER"}), notice=timedelta(days=5),
                                  maximum=timedelta(days=30), carrying_charge=D("0.5"))
        terms = m.MetalDeliveryTerms(kind="exact_date", prompt_dates=(prompt,), postponement=rule)
        result = terms.postpone(prompt, date(2027, 3, 27), requested_by="BUYER", requested_at=at(2027, 3, 1))
        assert result.carrying_charge_per_unit == 5
        for revised, party, when in ((date(2027, 3, 27), "SELLER", at(2027, 3, 1)),
                                     (date(2027, 5, 1), "BUYER", at(2027, 3, 1)),
                                     (date(2027, 3, 27), "BUYER", at(2027, 3, 15))):
            with pytest.raises(ForwardValidationError):
                terms.postpone(prompt, revised, requested_by=party, requested_at=when)
        with pytest.raises(ForwardValidationError):
            m.MetalDeliveryTerms(kind="exact_date", prompt_dates=(prompt,)).postpone(
                prompt, date(2027, 3, 20), requested_by="BUYER", requested_at=at(2027, 3, 1))

    def test_partial_delivery_and_warehouse(self) -> None:
        terms = m.MetalDeliveryTerms(kind="exact_date", prompt_dates=(date(2027, 3, 17),),
                                     locations=frozenset({"WH-ROT"}), warehouse_delivery=True,
                                     partial_permitted=True)
        outcome = terms.partial(q(100, "tonne"), (q(25, "tonne"), q(50, "tonne")))
        assert outcome.outstanding == q(25, "tonne")
        assert not outcome.complete
        strict = m.MetalDeliveryTerms(kind="exact_date", prompt_dates=(date(2027, 3, 17),))
        with pytest.raises(ForwardValidationError):
            strict.partial(q(100, "tonne"), (q(25, "tonne"),))
        copper = m.BaseMetalForward(contract=physical(), metal="copper", shape="cathode",
                                    lot_size=q(25, "tonne"), delivery=terms)
        assert copper.lots(q(100, "tonne")) == 4
        copper.check_warehouse("WH-ROT")
        with pytest.raises(ForwardValidationError):
            copper.check_warehouse("WH-OTHER")
        with pytest.raises(ForwardValidationError):
            m.BaseMetalForward(contract=physical(quantity=110), metal="copper", shape="cathode",
                               lot_size=q(25, "tonne"))


# --------------------------------------------------------------------------- 15.1 other families


class TestOtherFamilies:
    def test_ore_dry_tonnes_grade_and_penalties(self) -> None:
        ore = m.OreForward(contract=physical(commodity="IRON-ORE", price=100, quantity=170_000), metal="Fe",
                           base_grade=62, impurities=(
                               m.ImpurityScale(element="SiO2", threshold=D("4.5"), step=1, penalty=D("1.2"),
                                               rejection=9),))
        result = ore.settle(q(100_000, "tonne"), moisture_pct=8, assay={"Fe": 63, "SiO2": D("5.5")},
                            base_price=100)
        assert result.dry_tonnes == q(92_000, "tonne")
        assert result.unit_price == D(100) * 63 / 62 - D("1.2")
        rejected = ore.settle(q(100_000, "tonne"), moisture_pct=8, assay={"Fe": 63, "SiO2": 10}, base_price=100)
        assert rejected.rejectable == ("SiO2",)
        assert rejected.amount is None
        with pytest.raises(MissingForwardInputError):
            ore.settle(q(1, "tonne"), moisture_pct=8, assay={"Fe": 63}, base_price=100)

    def test_scrap_contamination_and_recovery(self) -> None:
        scrap = m.ScrapForward(contract=physical(commodity="CU-SCRAP"), ferrous=False, scrap_grade="Birch/Cliff",
                               metal_content=D(".95"), recovery=D(".98"),
                               contamination=(m.ContaminationAllowance(contaminant="plastic", allowance=D(".01"),
                                                                        rejection=D(".05")),))
        outcome = scrap.assess(q(100, "tonne"), {"plastic": D(".03")})
        assert outcome.payable == q(98, "tonne")
        assert outcome.recoverable == q(D("91.238"), "tonne")
        assert scrap.assess(q(100, "tonne"), {"plastic": D(".06")}).rejectable == ("plastic",)

    def test_gemstone_lots(self) -> None:
        lot = m.GemstoneLot(lot_id="L1", stones=(m.Stone(stone_id="S1", carats=D("1.2"), certificate="C1",
                                                         grading_lab="LAB"),
                                                 m.Stone(stone_id="S2", carats=D("0.8"), certificate="C2",
                                                         grading_lab="LAB")))
        gems = m.GemstoneForward(contract=physical(commodity="DIAMOND", quantity=2, unit="carat", price=5000,
                                                   quote="USD/carat"), lots=(lot,),
                                 approved_labs=frozenset({"LAB"}))
        assert gems.consideration("L1", 5000).amount == 10000
        assert gems.delivery_problems("L1", ["S1", "S9"]) == ("stone S2 not delivered", "stone S9 is not part of lot L1")
        with pytest.raises(ForwardValidationError):
            m.GemstoneForward(contract=physical(commodity="DIAMOND", quantity=2, unit="carat", price=5000,
                                                quote="USD/carat"),
                              lots=(m.GemstoneLot(lot_id="L2", stones=(m.Stone(stone_id="X", carats=1),)),))

    def test_battery_rare_earth_minor_and_ferrous(self) -> None:
        lithium = m.BatteryMetalForward(
            contract=physical(commodity="LCE", price=12000), material=m.BatteryMaterial(
                next(iter(m.BatteryMaterial)).value), chemical_form="carbonate",
            contained=m.ContainedBasis(basis="LCE", factor=D(".188"), reference="Li per LCE"),
            payable_fraction=D(".8"),
            specification=(QualityLimit(attribute_id="purity", unit="%", minimum=D("99.5")),))
        assert lithium.contained_quantity(q(100, "tonne")) == q(D("18.8"), "tonne")
        assert lithium.payable_price(10000) == 8000
        assert lithium.check_specification({}).conforms is None
        assert lithium.check_specification({"purity": D("99.2")}).conforms is False

        oxide = m.RareEarthForward(contract=physical(commodity="NDPR"), basis="oxide", component="Nd2O3",
                                   minimum_concentration=D(".99"), minimum_purity=D(".995"),
                                   element_per_oxide=D(".857"))
        assert oxide.contained(q(10, "tonne"), D(".995")) == q(D("9.95"), "tonne")
        assert oxide.oxide_to_element(q(10, "tonne")) == q(D("8.57"), "tonne")
        with pytest.raises(ForwardValidationError):
            oxide.contained(q(10, "tonne"), D(".9"))
        with pytest.raises(ForwardValidationError):
            m.RareEarthForward(contract=physical(commodity="TREO"), basis="total_oxides", component="Nd2O3",
                               minimum_concentration=D(".9"))

        cobalt = m.MinorMetalForward(contract=physical(commodity="IN", quantity=1000, unit="kg", price=300,
                                                       quote="USD/kg"),
                                     metal="indium", form="ingot", minimum_purity=D(".9999"),
                                     lot=m.LotSpecification(lot_size=q(1000, "kg"), tolerance=D(".02")))
        assert cobalt.lot_problems(q(1010, "kg"), purity=D(".99995"), form="ingot") == ()
        assert len(cobalt.lot_problems(q(1100, "kg"), purity=D(".999"), form="powder")) == 3

        rebar = m.FerrousForward(contract=physical(commodity="REBAR", price=600), product="rebar",
                                 metallurgy_reference="BS4449 B500B",
                                 dimensions=(m.Dimension(name="diameter", nominal=16, unit="mm",
                                                         tolerance=D(".5")),),
                                 limits=(QualityLimit(attribute_id="yield", unit="MPa", minimum=500),))
        assert rebar.check(dimensions={"diameter": D("16.2")}, certificate={"yield": 520}).conforms is True
        assert rebar.check(dimensions={"diameter": 17}, certificate={"yield": 520}).conforms is False
        uncertified = rebar.check(dimensions={"diameter": 16}, certificate=None)
        assert uncertified.conforms is False
        assert "mill_certificate" in uncertified.breaches
