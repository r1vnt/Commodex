"""Section 16: agricultural forwards."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest

from commodex.instruments.forwards import (
    CommodityReference,
    ForwardDeliveryTerms,
    ForwardInstrument,
    ForwardQuantityTerms,
    ForwardSettlementTerms,
    ForwardValidationError,
    SpecificationReference,
)
from commodex.instruments.forwards import agriculture as a
from commodex.instruments.forwards import contracts as c
from commodex.instruments.forwards import pricing as p
from commodex.instruments.forwards.commodity import QualityLimit
from commodex.instruments.forwards.exceptions import MissingForwardInputError
from commodex.instruments.forwards.flexibility.embedded_options import (
    EmbeddedOptionReference,
)
from commodex.instruments.forwards.quantities import QuantityAmount

TRADE = date(2026, 11, 2)


def at(*args) -> datetime:
    return datetime(*args, tzinfo=UTC)


def q(value, unit="tonne") -> QuantityAmount:
    return QuantityAmount(value, unit)


def physical(*, commodity="WHEAT", quantity=1000, unit="tonne", price=250, quote="USD/tonne"):
    terms = p.fixed_price(price, currency=quote.split("/")[0], quotation_unit=quote)
    definition = ForwardInstrument(
        instrument_id="AG", commodity=CommodityReference(commodity_id=commodity),
        specification=SpecificationReference(specification_id=f"{commodity}-SPEC"), trade_date=TRADE,
        quantity_terms=ForwardQuantityTerms(quantity=quantity, unit=unit), pricing_terms=terms,
        delivery_terms=ForwardDeliveryTerms(delivery_start=date(2027, 9, 1), delivery_end=date(2027, 10, 31)),
        settlement_terms=ForwardSettlementTerms(settlement_method="physical", settlement_currency=terms.currency),
        maturity_date=date(2027, 10, 31),
    )
    return c.deliverable(definition, direction="buy")


FLOOR = EmbeddedOptionReference("FLOOR", "price", "SELLER", "european", valuation_owner="options")
SWING = EmbeddedOptionReference("VOL", "volume", "BUYER", "american", valuation_owner="options")


# --------------------------------------------------------------------------- 16.2 classification


class TestClassification:
    @pytest.mark.parametrize(("components", "expected"), [
        ({"reference_fixed": True, "basis_fixed": True}, "fixed_price"),
        ({"reference_fixed": False, "basis_fixed": True}, "basis"),
        ({"reference_fixed": True, "basis_fixed": False}, "hedge_to_arrive"),
        ({"reference_fixed": False, "basis_fixed": True, "pricing_by_call": True}, "price_to_be_fixed"),
        ({"reference_fixed": False, "basis_fixed": False, "delivered_before_pricing": True}, "delayed_pricing"),
    ])
    def test_price_components_decide_the_label(self, components, expected) -> None:
        result = a.classify_arrangement(a.EconomicComponents(**components))
        assert result.arrangements[0] == expected
        assert result.linear

    def test_minimum_price_needs_its_option(self) -> None:
        with pytest.raises(ForwardValidationError):
            a.EconomicComponents(reference_fixed=False, basis_fixed=True, minimum_price=200)
        result = a.classify_arrangement(a.EconomicComponents(reference_fixed=False, basis_fixed=True,
                                                             minimum_price=200, options=(FLOOR,)))
        assert "minimum_price" in result
        assert "basis" in result
        assert not result.linear
        assert result.options == (FLOOR,)

    def test_combined_labels(self) -> None:
        result = a.classify_arrangement(a.EconomicComponents(
            reference_fixed=False, basis_fixed=True, reference_averaged=True, production_linked=True,
            quantity_flexible=True, options=(SWING,)))
        assert result.arrangements == ("basis", "average_price", "production_linked", "quantity_flexible")
        with pytest.raises(ForwardValidationError):
            a.EconomicComponents(reference_fixed=True, basis_fixed=True, quantity_flexible=True)
        with pytest.raises(ForwardValidationError):
            a.classify_arrangement(a.EconomicComponents(reference_fixed=False, basis_fixed=False))

    def test_forward_exposes_classification(self) -> None:
        forward = a.GrainForward(contract=physical(), grain="wheat", arrangement=a.EconomicComponents(
            reference_fixed=True, basis_fixed=True))
        assert forward.classification().arrangements == ("fixed_price",)
        with pytest.raises(MissingForwardInputError):
            a.GrainForward(contract=physical(), grain="wheat").classification()


# --------------------------------------------------------------------------- 16.3 basis contracts


def basis_contract(**extra):
    terms = {"contract_id": "BC-1", "delivery_obligation_id": "DEL-1", "reference_contract": "ZWH27",
             "quantity": q(5000, "bushel"), "currency": "USD", "delivery_start": date(2027, 2, 1),
             "delivery_end": date(2027, 2, 28)}
    terms.update(extra)
    return a.BasisContract(**terms)


def pricing(pricing_id, quantity, price, when, contract="ZWH27"):
    return a.ReferencePricing(pricing_id=pricing_id, priced_at=when, quantity=q(quantity, "bushel"), price=D(price),
                              reference_contract=contract)


class TestBasisContracts:
    def test_fixed_basis_then_partial_then_full_pricing(self) -> None:
        contract = basis_contract(basis=D("-0.30"), pricing_deadline=at(2027, 1, 31))
        assert a.basis_position(contract, (), as_of=at(2026, 12, 1)).status == "basis_fixed"
        events = (pricing("P1", 3000, "4.50", at(2026, 12, 5)), pricing("P2", 2000, "4.60", at(2027, 1, 10)))
        partial = a.basis_position(contract, events, as_of=at(2026, 12, 31))
        assert partial.status == "partially_priced"
        assert partial.unpriced == q(2000, "bushel")
        assert partial.purchase_price is None
        full = a.basis_position(contract, events, as_of=at(2027, 1, 31))
        assert full.status == "fully_priced"
        assert full.reference_price == D("4.54")
        assert full.purchase_price == D("4.24")

    def test_fixed_reference_with_open_basis(self) -> None:
        contract = basis_contract(reference_price=D("4.50"))
        position = a.basis_position(contract, (), as_of=at(2026, 12, 1))
        assert position.status == "reference_fixed"
        done = a.basis_position(contract, (a.BasisFixing(fixed_at=at(2026, 12, 2), basis=D("-0.25")),),
                                as_of=at(2026, 12, 3))
        assert done.purchase_price == D("4.25")
        with pytest.raises(ForwardValidationError):
            a.basis_position(contract, (pricing("P1", 100, "4.4", at(2026, 12, 2)),), as_of=at(2026, 12, 3))

    def test_rollover_adjusts_basis_and_keeps_delivery(self) -> None:
        rule = a.RolloverRule(holder="SELLER", eligible_contracts=("ZWH27", "ZWK27", "ZWN27"))
        contract = basis_contract(basis=D("-0.30"), rollover=rule)
        roll = a.ReferenceRoll(rolled_at=at(2026, 12, 1), party="SELLER", from_contract="ZWH27",
                               to_contract="ZWK27", spread=D("-0.10"), fee=D("0.02"))
        priced = pricing("P1", 5000, "4.70", at(2026, 12, 10), contract="ZWK27")
        position = a.basis_position(contract, (roll, priced), as_of=at(2026, 12, 31))
        assert position.reference_contract == "ZWK27"
        assert position.basis == D("-0.40")
        assert position.purchase_price == D("4.32")
        assert (position.delivery_start, position.delivery_obligation_id) == (date(2027, 2, 1), "DEL-1")
        with pytest.raises(ForwardValidationError):
            a.basis_position(basis_contract(basis=D("-0.30")), (roll,), as_of=at(2026, 12, 31))
        backwards = a.ReferenceRoll(rolled_at=at(2026, 12, 1), party="SELLER", from_contract="ZWH27",
                                    to_contract="ZWH27", spread=0)
        with pytest.raises(ForwardValidationError):
            a.basis_position(contract, (backwards,), as_of=at(2026, 12, 31))
        with pytest.raises(ForwardValidationError):
            a.basis_position(contract, (roll.__class__(rolled_at=at(2026, 12, 1), party="BUYER",
                                                       from_contract="ZWH27", to_contract="ZWK27", spread=0),),
                             as_of=at(2026, 12, 31))

    def test_hedge_to_arrive_roll_moves_reference(self) -> None:
        rule = a.RolloverRule(holder="SELLER", eligible_contracts=("ZWH27", "ZWK27"))
        contract = basis_contract(reference_price=D("4.50"), rollover=rule)
        roll = a.ReferenceRoll(rolled_at=at(2026, 12, 1), party="SELLER", from_contract="ZWH27",
                               to_contract="ZWK27", spread=D("-0.10"))
        position = a.basis_position(contract, (roll,), as_of=at(2026, 12, 2))
        assert position.reference_price == D("4.60")

    def test_delivery_change_deadline_and_overpricing(self) -> None:
        contract = basis_contract(basis=D("-0.30"), pricing_deadline=at(2027, 1, 31))
        change = a.DeliveryPeriodChange(changed_at=at(2026, 12, 1), delivery_start=date(2027, 3, 1),
                                        delivery_end=date(2027, 3, 31), basis_adjustment=D("0.05"))
        position = a.basis_position(contract, (change,), as_of=at(2027, 2, 2))
        assert (position.delivery_start, position.reference_contract) == (date(2027, 3, 1), "ZWH27")
        assert position.basis == D("-0.25")
        assert position.overdue
        with pytest.raises(ForwardValidationError):
            a.basis_position(contract, (pricing("LATE", 5000, "4.5", at(2027, 2, 1)),), as_of=at(2027, 2, 2))
        with pytest.raises(ForwardValidationError):
            a.basis_position(contract, (pricing("BIG", 6000, "4.5", at(2026, 12, 1)),), as_of=at(2026, 12, 2))


# --------------------------------------------------------------------------- 16.4 production


def production(**extra):
    terms = {"harvest_start": date(2027, 7, 1), "harvest_end": date(2027, 8, 31),
             "locations": frozenset({"FARM-A"}), "production_share": D(".8"), "minimum": q(500),
             "maximum": q(900), "excused_causes": frozenset({"drought"}),
             "remedies": ("replacement_supply", "cash_compensation"), "replacement_origins": frozenset({"AU"})}
    terms.update(extra)
    return a.ProductionTerms(**terms)


def harvest(quantity, **extra):
    terms = {"harvested": q(quantity), "location": "FARM-A", "harvested_on": date(2027, 7, 20)}
    terms.update(extra)
    return a.HarvestOutcome(**terms)


class TestProduction:
    def test_production_linked_obligation_bounds(self) -> None:
        assert a.assess_production(production(), harvest(1000), delivered=q(800)).obligation == q(800)
        assert a.assess_production(production(), harvest(400), delivered=q(500)).obligation == q(500)
        assert a.assess_production(production(), harvest(2000), delivered=q(900)).obligation == q(900)

    def test_shortfall_after_excuses_and_replacement(self) -> None:
        result = a.assess_production(production(), harvest(1000, excused={"drought": q(50), "pests": q(30)}),
                                     delivered=q(600), replacements=(
                                         a.ReplacementSupply(supply_id="R1", quantity=q(100), origin="AU"),
                                         a.ReplacementSupply(supply_id="R2", quantity=q(40), origin="XX")))
        assert result.excused == q(50)
        assert result.replacement == q(100)
        assert result.shortfall == q(50)
        assert result.remedies == ("replacement_supply", "cash_compensation")
        assert any("pests" in problem for problem in result.problems)
        assert any("R2" in problem for problem in result.problems)

    def test_ineligible_location_and_quality(self) -> None:
        result = a.assess_production(production(minimum=None), harvest(1000, location="FARM-Z"), delivered=q(0))
        assert not result.eligible_location
        assert result.obligation == q(0)
        graded = production(quality=(QualityLimit(attribute_id="moisture", unit="%", maximum=14),))
        with pytest.raises(MissingForwardInputError):
            a.assess_production(graded, harvest(1000), delivered=q(800))
        poor = a.assess_production(graded, harvest(1000, measurements={"moisture": 16}), delivered=q(800))
        assert poor.quality.conforms is False
        with pytest.raises(ForwardValidationError):
            a.assess_production(production(remedies=(), replacement_origins=None), harvest(1000), delivered=q(0),
                                replacements=(a.ReplacementSupply(supply_id="R", quantity=q(1), origin="AU"),))


# --------------------------------------------------------------------------- 16.1 commodity families


class TestFamilies:
    def test_grain_bushels_moisture_and_protein(self) -> None:
        grain = a.GrainForward(contract=physical(quantity=5000, unit="bushel", price=D("4.5"), quote="USD/bushel"),
                               grain="wheat", crop_year=2027, bushel_weight=q(60, "lb"),
                               moisture=a.MoistureShrink(base_pct=15, shrink_per_point=D("1.3"), rejection_pct=20),
                               protein=a.ProteinSchedule(base_pct=12, step_pct=D(".5"), premium_per_step=2,
                                                         discount_per_step=3))
        assert abs(grain.to_mass(q(1000, "bushel")).magnitude - D("27.2155422")) < D("0.000001")
        assert abs(grain.to_bushels(q(D("27.2155422"))).magnitude - 1000) < D("0.001")
        assert grain.payable_quantity(q(1000), moisture_pct=17) == q(974)
        assert grain.protein_adjustment(D("13.2")) == 4
        assert grain.protein_adjustment(D("11.4")) == -3
        with pytest.raises(ForwardValidationError):
            grain.payable_quantity(q(1000), moisture_pct=21)
        with pytest.raises(ForwardValidationError):
            a.GrainForward(contract=physical(quantity=5000, unit="bushel", price=D("4.5"), quote="USD/bushel"),
                           grain="wheat")

    def test_oilseed_vegetable_oil_and_sugar(self) -> None:
        seed = a.OilseedForward(contract=physical(commodity="RAPESEED", price=500), seed="rapeseed",
                                oil=a.OilContentTerms(basis_pct=40, factor=D("1.5"), cap_pct=46))
        assert seed.oil_adjustment(500, 42) == 15
        assert seed.oil_adjustment(500, 48) == 45
        oil = a.VegetableOilForward(contract=physical(commodity="CPO", price=900), oil="palm", grade="CPO",
                                    allowances=(a.OilQualityAllowance(attribute="FFA", maximum_pct=5,
                                                                      discount_per_point=9, rejection_pct=7),))
        assert oil.quality_discount({"FFA": D("5.5")}) == (D("4.5"), ())
        assert oil.quality_discount({"FFA": 8})[1] == ("FFA",)
        sugar = a.SugarForward(contract=physical(commodity="RAW-SUGAR", price=400), product="raw",
                               polarisation=a.PolarisationScale(base=96, premium_per_degree=D(".015"),
                                                                discount_per_degree=D(".015"), minimum=93,
                                                                maximum=99))
        assert sugar.polarisation_adjustment(400, D("97.5")) == 9
        with pytest.raises(ForwardValidationError):
            sugar.polarisation_adjustment(400, 92)
        with pytest.raises(ForwardValidationError):
            a.SugarForward(contract=physical(commodity="RAW-SUGAR"), product="raw", maximum_icumsa=45)

    def test_coffee_cocoa_cotton_rubber(self) -> None:
        coffee = a.CoffeeForward(contract=physical(commodity="COFFEE", price=4000), species="arabica",
                                 grade="SHB EP", origins=frozenset({"GT"}), shipment_start=date(2027, 3, 1),
                                 shipment_end=date(2027, 3, 31), differential=D("0.25"),
                                 reference_contract="KCK27", screen_size=17, maximum_defects=8)
        assert coffee.physical_price(D("2.10")) == D("2.35")
        assert coffee.grade_problems(screen_size=16, defects=10) == ("screen 16 is below 17", "10 defects exceed 8")
        with pytest.raises(ForwardValidationError):
            coffee.check_shipment(date(2027, 4, 2))
        cocoa = a.CocoaForward(contract=physical(commodity="COCOA", price=3000), crop="main", crop_year="2026/27",
                               grade="GF", origins=frozenset({"CI", "GH"}), origin_differentials={"GH": 120},
                               maximum_bean_count=100)
        assert cocoa.origin_adjustment("GH").amount == 120
        assert cocoa.origin_adjustment("CI") is None
        with pytest.raises(ForwardValidationError):
            cocoa.origin_adjustment("EC")
        assert cocoa.bean_count_breach(105) is not None
        cotton = a.CottonForward(contract=physical(commodity="COTTON", quantity=100_000, unit="lb", price=D(".8"),
                                                   quote="USD/lb"), base_grade="31-3", base_staple="35",
                                 grade_differentials={"41-4": D("-2.5")}, staple_differentials={"34": -1},
                                 micronaire_range=(D("3.5"), D("4.9")), micronaire_discount=D("1.5"))
        assert cotton.quality_adjustment(grade="41-4", staple="34", micronaire=D("5.1")) == -5
        assert cotton.quality_adjustment(grade="31-3", staple="35", micronaire=4) == 0
        with pytest.raises(ForwardValidationError):
            cotton.quality_adjustment(grade="51-5", staple="35", micronaire=4)
        rubber = a.RubberForward(contract=physical(commodity="LATEX"), grade="HA", form="latex",
                                 minimum_drc=D(".6"))
        assert rubber.dry_rubber(q(100), D(".61")) == q(61)
        assert rubber.delivery_problems(grade="HA", form="sheet") == ("form sheet differs from the agreed latex",)

    def test_livestock_dairy_feed_wool(self) -> None:
        cattle = a.LivestockForward(contract=physical(commodity="CATTLE", quantity=60_000, unit="kg", price=4,
                                                      quote="USD/kg"), species="cattle", basis="headcount",
                                    headcount=100, price_per_head=1200, minimum_weight=q(500, "kg"))
        assert cattle.consideration(head=100).amount == 120000
        assert cattle.weight_problems([q(550, "kg"), q(480, "kg")]) == ("animal 2 is below the minimum weight",)
        weighed = a.LivestockForward(contract=physical(commodity="CATTLE", quantity=60_000, unit="kg", price=4,
                                                       quote="USD/kg"), species="cattle", basis="live_weight",
                                     headcount=100)
        assert weighed.consideration(head=100, weight=q(59_000, "kg"), unit_price=4).amount == 236000
        milk = a.DairyForward(contract=physical(commodity="MILK", quantity=10_000, unit="kg", price=D(".4"),
                                                quote="USD/kg"), product="milk",
                              component_rates={"butterfat": 6, "protein": 9})
        assert milk.consideration(q(10_000, "kg"), composition={"butterfat": 4, "protein": D("3.3")}).amount == 5370
        with pytest.raises(ForwardValidationError):
            a.DairyForward(contract=physical(commodity="MILK", quantity=10_000, unit="kg"), product="milk",
                           component_rates={"total_solids": 5, "protein": 9})
        with pytest.raises(ForwardValidationError):
            a.FeedForward(contract=physical(commodity="SBM"), product="meal", ingredient="soybean meal")
        feed = a.FeedForward(contract=physical(commodity="SBM"), product="meal", ingredient="soybean meal",
                             quality=(QualityLimit(attribute_id="protein", unit="%", minimum=46),))
        assert feed.check_quality({"protein": 47}).conforms is True
        wool = a.WoolForward(contract=physical(commodity="WOOL", quantity=1000, unit="kg", price=10, quote="USD/kg"),
                             clip_reference="CLIP-27", basis="clean", maximum_micron=19, minimum_staple_mm=70)
        assert wool.consideration(q(1000, "kg"), unit_price=10, yield_fraction=D(".65")).amount == 6500
        assert wool.quality_problems(micron=20, staple_mm=65) == (
            "20 micron is coarser than 19", "staple length 65 is outside the limit 70")

    def test_seafood_and_speciality(self) -> None:
        catch = a.SeafoodForward(contract=physical(commodity="TUNA"), species="skipjack",
                                 size_grades=frozenset({"1.8-3.4kg"}), preservation="frozen",
                                 catch_areas=frozenset({"FAO71"}),
                                 production=production(locations=frozenset({"FAO71"}), replacement_origins=None))
        assert catch.delivery_problems(size_grade="1.8-3.4kg", preservation="frozen", catch_area="FAO71",
                                       catch_certificate="CC-1") == ()
        assert len(catch.delivery_problems(size_grade="small", preservation="fresh", catch_area="FAO61")) == 4
        tea = a.SpecialityForward(contract=physical(commodity="TEA", quantity=10, price=3000), product="tea",
                                  name="Assam CTC", named_grades=frozenset({"BP1"}), lot_ids=("L1", "L2"),
                                  required_certifications=frozenset({"RA"}))
        assert tea.delivery_problems(grade="BP1", lot_ids=["L1", "L2"], certifications=["RA"]) == ()
        assert tea.delivery_problems(grade="PF1", lot_ids=["L1"], certifications=[]) == (
            "grade PF1 is not an eligible grade", "lot L2 not delivered", "missing certification RA")


class TestRollAfterPartialPricing:
    def test_unpriced_remainder_rolls_when_permitted(self) -> None:
        strict = a.RolloverRule(holder="SELLER", eligible_contracts=("ZWH27", "ZWK27"))
        relaxed = a.RolloverRule(holder="SELLER", eligible_contracts=("ZWH27", "ZWK27"), roll_unpriced_remainder=True)
        first = pricing("P1", 2000, "4.50", at(2026, 11, 20))
        roll = a.ReferenceRoll(rolled_at=at(2026, 12, 1), party="SELLER", from_contract="ZWH27",
                               to_contract="ZWK27", spread=D("-0.10"), fee=D("0.02"))
        second = pricing("P2", 3000, "4.70", at(2026, 12, 10), contract="ZWK27")
        with pytest.raises(ForwardValidationError):
            a.basis_position(basis_contract(basis=D("-0.30"), rollover=strict), (first, roll), as_of=at(2026, 12, 31))
        position = a.basis_position(basis_contract(basis=D("-0.30"), rollover=relaxed), (first, roll, second),
                                    as_of=at(2026, 12, 31))
        # Tranche 1: 4.50 - 0.30 = 4.20 on 2,000; tranche 2: 4.70 - 0.40 + 0.02 = 4.32 on 3,000.
        assert position.basis == D("-0.36") and position.reference_price == D("4.62")
        assert position.purchase_price == D("4.272")
        full = pricing("P3", 5000, "4.50", at(2026, 11, 20))
        with pytest.raises(ForwardValidationError):
            a.basis_position(basis_contract(basis=D("-0.30"), rollover=relaxed), (full, roll), as_of=at(2026, 12, 31))
