"""Section 17: industrial commodity forwards."""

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
from commodex.instruments.forwards import contracts as c
from commodex.instruments.forwards import industrial as ind
from commodex.instruments.forwards import pricing as p
from commodex.instruments.forwards.commodity import QualityLimit
from commodex.instruments.forwards.exceptions import MissingForwardInputError
from commodex.instruments.forwards.flexibility.rights import ChoiceRight
from commodex.instruments.forwards.flexibility.substitution import (
    ProductSubstitutionRight,
    SubstituteProduct,
)
from commodex.instruments.forwards.quantities import QuantityAmount
from commodex.instruments.forwards.quantities.fixed import FlowRate
from commodex.instruments.forwards.quantities.scheduled import monthly_schedule
from commodex.instruments.observables.types import ObservableReference, ObservationKey

TRADE = date(2026, 11, 2)


def q(value, unit="tonne") -> QuantityAmount:
    return QuantityAmount(value, unit)


def instrument(*, commodity="X", quantity=300, unit="tonne", price=500, quote="USD/tonne", method="physical",
               start=date(2027, 3, 1), end=date(2027, 5, 31)):
    terms = p.fixed_price(price, currency="USD", quotation_unit=quote)
    return ForwardInstrument(
        instrument_id="I", commodity=CommodityReference(commodity_id=commodity),
        specification=SpecificationReference(specification_id=f"{commodity}-SPEC"), trade_date=TRADE,
        quantity_terms=ForwardQuantityTerms(quantity=quantity, unit=unit), pricing_terms=terms,
        delivery_terms=ForwardDeliveryTerms(delivery_start=start, delivery_end=end),
        settlement_terms=ForwardSettlementTerms(settlement_method=method, settlement_currency="USD"),
        maturity_date=end,
    )


def contract(**terms):
    inst = instrument(**terms)
    if terms.get("method") != "cash":
        return c.deliverable(inst, direction="buy")
    fixing = c.PriceFixing(name="IDX", reference=ObservableReference(observable_id="IDX"),
                           key=ObservationKey(observation_date=date(2027, 5, 31)))
    reference = p.indexed_price(fixing, currency="USD", quotation_unit=terms.get("quote", "USD/tonne"))
    return c.cash_settled(inst, reference=reference, direction="buy")


def chemical(**extra):
    return ind.ChemicalForward(contract=contract(commodity="NAOH"), chemical="sodium hydroxide", **extra)


SCHEDULE = monthly_schedule({(2027, 3): 100, (2027, 4): 100, (2027, 5): 100}, "tonne")
ORDERS = ind.OrderTerms(minimum_order=q(20), order_multiple=q(5), lead_time_days=7)


def order(oid, qty, delivery, ordered=date(2027, 2, 1)):
    return ind.PurchaseOrder(order_id=oid, quantity=q(qty), ordered_on=ordered, delivery_date=delivery)


# --------------------------------------------------------------------------- shared terms


class TestSupplyProgramme:
    def test_order_terms_and_period_limits(self) -> None:
        supply = ind.SupplyProgramme(schedule=SCHEDULE, order_terms=ORDERS, period_tolerance=D(".1"))
        first, second = order("O1", 60, date(2027, 3, 10)), order("O2", 50, date(2027, 3, 20))
        assert supply.check_order(first) == ()
        assert supply.check_order(second, [first]) == ()  # 110 is within 100 + 10%
        assert any("above the scheduled" in m for m in supply.check_order(order("O3", 20, date(2027, 3, 25)),
                                                                           [first, second]))
        problems = supply.check_order(order("O4", 17, date(2027, 4, 5), ordered=date(2027, 4, 1)))
        assert len(problems) == 3  # below minimum, not a multiple of 5, 4 days notice
        assert supply.check_order(order("O5", 20, date(2027, 7, 1)))[0].startswith("delivery on")

    def test_position_keeps_schedule_and_orders(self) -> None:
        supply = ind.SupplyProgramme(schedule=SCHEDULE, order_terms=ORDERS)
        march, april, may = supply.position([order("O1", 60, date(2027, 3, 10)), order("O2", 40, date(2027, 4, 2))])
        assert (march.label, march.remaining, march.order_ids) == ("2027-03", q(40), ("O1",))
        assert april.remaining == q(60) and may.ordered == q(0)
        with pytest.raises(ForwardValidationError):
            supply.position([order("O9", 20, date(2027, 9, 1))])

    def test_schedule_unit_must_match_contract(self) -> None:
        litres = monthly_schedule({(2027, 3): 100}, "L")
        with pytest.raises(ForwardValidationError):
            chemical(supply=ind.SupplyProgramme(schedule=litres))
        assert chemical(supply=ind.SupplyProgramme(schedule=monthly_schedule({(2027, 3): 100}, "kg"))).supply


class TestBatchesPackagingAcceptance:
    def test_batch_identity(self) -> None:
        forward = chemical(
            quality=(QualityLimit(attribute_id="naoh", unit="1", minimum=D(".49")),),
            batches=ind.BatchRequirements(approved_manufacturers=("ChemCo",), approved_plants=("P1",),
                                          maximum_age_days=90, required_certificates=("COA",)),
        )
        good = ind.ProductionBatch(batch_id="B1", manufacturer="ChemCo", plant="P1", produced_on=date(2027, 2, 1),
                                   quantity=q(25), measurements={"naoh": ".5"}, certificates=("COA",))
        assert forward.check_batch(good, delivered_on=date(2027, 3, 1)) == ()
        bad = ind.ProductionBatch(batch_id="B2", manufacturer="Other", produced_on=date(2026, 10, 1),
                                  quantity=q(25), measurements={"naoh": ".48"})
        problems = forward.check_batch(bad, delivered_on=date(2027, 3, 1))
        assert len(problems) == 5  # manufacturer, plant unknown, age, certificate, NaOH below minimum

    def test_packaging(self) -> None:
        bags = ind.PackagingRequirement(packaging_type="bag", unit_size=q(25, "kg"), unit_tolerance=D(".01"),
                                        labelling=("UN1823",))
        assert bags.problems(packaging_type="bag", total=q(1, "tonne"), units=40, labels=["UN1823"]) == ()
        assert bags.problems(packaging_type="bag", total=q(990, "kg"), units=40, labels=["UN1823"]) == ()
        assert len(bags.problems(packaging_type="drum", total=q(980, "kg"), units=40)) == 3
        with pytest.raises(MissingForwardInputError):
            bags.problems(packaging_type="bag", total=q(1))

    def test_acceptance(self) -> None:
        terms = ind.AcceptanceTerms(
            limits=(QualityLimit(attribute_id="purity", unit="1", minimum=D(".995")),
                    QualityLimit(attribute_id="water", unit="1", maximum=D(".001"))),
            rejection_limits=(QualityLimit(attribute_id="purity", unit="1", minimum=D(".99")),),
            discount_rates={"purity": 1000}, inspection_days=14, deemed_acceptance=True,
        )
        delivered = date(2027, 3, 1)
        ok = terms.assess({"purity": ".996", "water": "0"}, delivered_on=delivered, as_of=delivered)
        assert ok.status is ind.AcceptanceStatus.ACCEPTED
        discounted = terms.assess({"purity": ".993", "water": "0"}, delivered_on=delivered, as_of=delivered)
        assert discounted.status is ind.AcceptanceStatus.ACCEPTED_WITH_ADJUSTMENT
        assert discounted.discount_per_unit == 2
        assert terms.assess({"purity": ".985", "water": "0"}, delivered_on=delivered,
                            as_of=delivered).status is ind.AcceptanceStatus.REJECTABLE
        assert terms.assess({"purity": ".996", "water": ".002"}, delivered_on=delivered,
                            as_of=delivered).status is ind.AcceptanceStatus.REJECTABLE
        assert terms.assess({"purity": ".996"}, delivered_on=delivered,
                            as_of=date(2027, 3, 10)).status is ind.AcceptanceStatus.PENDING
        assert terms.assess({"purity": ".996"}, delivered_on=delivered,
                            as_of=date(2027, 3, 20)).status is ind.AcceptanceStatus.DEEMED_ACCEPTED
        with pytest.raises(ForwardValidationError):
            ind.AcceptanceTerms(limits=terms.limits, deemed_acceptance=True)


class TestPricingCapacitySubstitution:
    def test_cost_indexed_price(self) -> None:
        terms = ind.cost_indexed_price(
            100, [ind.CostComponent("energy", D(".6"), "energy", 50)], fixed_share=D(".4"),
            currency="USD", quotation_unit="USD/tonne")
        # 100 x (0.4 + 0.6 x 60/50) = 112
        assert p.resolve_forward_price(terms, parameters={"energy": 60}).unit_price == 112
        with pytest.raises(ForwardValidationError):
            ind.cost_indexed_price(100, [ind.CostComponent("energy", D(".5"), "energy", 50)], fixed_share=D(".4"),
                                   currency="USD", quotation_unit="USD/tonne")

    def test_capacity(self) -> None:
        cap = ind.CapacityRequirement(capacity=FlowRate(500, "m^3/hour"), start=date(2027, 3, 1),
                                      end=date(2027, 3, 31), minimum_availability=D(".98"))
        assert cap.exceedances({"h1": FlowRate(450, "m^3/hour"), "h2": FlowRate(13, "m^3/minute")}) == {"h2": 280}
        assert cap.availability_shortfall(available_hours=700, total_hours=720) == D(".98") - D(700) / D(720)
        assert cap.availability_shortfall(available_hours=720, total_hours=720) == 0
        assert cap.reserved_quantity() == q(360000, "m^3")

    def test_substitution_origin_and_physical_only(self) -> None:
        right = ChoiceRight(right_id="SUB", holder="seller", options=("NAOH50", "KOH50"),
                            deadline=datetime(2027, 2, 1, tzinfo=UTC))
        sub = ProductSubstitutionRight(right=right, base_product="NAOH50", substitutes=(
            SubstituteProduct("KOH50", "KOH-SPEC", "tonne", D("1.4")),))
        forward = chemical(substitution=sub, origins=("NL", "DE"))
        assert forward.substitutable("KOH50") and not forward.substitutable("NH3")
        assert forward.check_origin("NL") is None and forward.check_origin("CN")
        with pytest.raises(ForwardValidationError):
            ind.ChemicalForward(contract=contract(method="cash"), chemical="NaOH",
                                packaging=ind.PackagingRequirement(packaging_type="bulk"))


# --------------------------------------------------------------------------- families


class TestFamilies:
    def test_chemicals(self) -> None:
        assert ind.valid_cas_number("1310-73-2") and not ind.valid_cas_number("1310-73-3")
        with pytest.raises(ForwardValidationError):
            chemical(cas_number="1310-73-3")
        forward = chemical(cas_number="1310-73-2", concentration_basis=1)
        assert forward.payable_quantity(q(100), concentration=".49") == q(49)
        with pytest.raises(ForwardValidationError):
            chemical().payable_quantity(q(100), concentration=".5")

    def test_petrochemicals(self) -> None:
        ethylene = ind.PetrochemicalForward(contract=contract(), product="Ethylene", minimum_purity=D(".999"),
                                            feedstock_references=("naphtha",))
        assert ethylene.category is ind.PetrochemicalType.OLEFIN
        assert ethylene.purity_problem(D(".998")) and ethylene.purity_problem(1) is None
        with pytest.raises(ForwardValidationError):
            ind.PetrochemicalForward(contract=contract(), product="benzene", category="olefin")
        with pytest.raises(ForwardValidationError):
            ind.PetrochemicalForward(contract=contract(), product="cumene")
        with pytest.raises(ForwardValidationError):
            ind.PetrochemicalForward(contract=contract(), product="naphtha", feedstock_references=("crude",))

    def test_plastics(self) -> None:
        grade = ind.PolymerGrade(grade_id="HD5502", polymer="HDPE", manufacturer="PolyCo",
                                 melt_flow_index=(D(".3"), D(".5")), density=(D(".952"), D(".956")))
        bags = ind.PackagingRequirement(packaging_type="bag", unit_size=q(25, "kg"))
        forward = ind.PlasticForward(contract=contract(), polymer="HDPE", eligible_grades=(grade,), packaging=bags)
        assert forward.lot_problems("HD5502", manufacturer="PolyCo", melt_flow_index=".4", density=".954") == ()
        assert len(forward.lot_problems("HD5502", manufacturer="Other", melt_flow_index=".6")) == 3
        assert forward.lot_problems("LD100", manufacturer="PolyCo")
        with pytest.raises(ForwardValidationError):
            ind.PlasticForward(contract=contract(), polymer="HDPE", eligible_grades=(grade,))
        off = ind.PolymerGrade(grade_id="WS1", polymer="HDPE", manufacturer="PolyCo", prime=False)
        with pytest.raises(ForwardValidationError):
            ind.PlasticForward(contract=contract(), polymer="HDPE", eligible_grades=(off,), packaging=bags)

    def test_fertilisers(self) -> None:
        urea = ind.NutrientAnalysis(N=46)
        forward = ind.FertiliserForward(contract=contract(), product="urea", guaranteed=urea, season="Spring-27",
                                        season_start=date(2027, 2, 1), season_end=date(2027, 6, 30))
        assert urea.label == "46-0-0"
        assert forward.nutrient_quantities(q(1000)) == {"N": q(460)}
        assert forward.price_adjustment(ind.NutrientAnalysis(N=D("45.5")), unit_price=400) == D(400) * D("-.5") / 46
        assert forward.price_adjustment(ind.NutrientAnalysis(N=47), unit_price=400) == 0
        with pytest.raises(ForwardValidationError):
            ind.FertiliserForward(contract=contract(), product="urea", guaranteed=urea, season="Spring-27",
                                  season_start=date(2027, 4, 1), season_end=date(2027, 6, 30))

    def test_industrial_gas_statement(self) -> None:
        gas_contract = contract(commodity="N2", unit="m^3", quote="USD/m^3", price=D(".2"))
        cap = ind.CapacityRequirement(capacity=FlowRate(100, "m^3/hour"), start=date(2027, 3, 1),
                                      end=date(2027, 6, 1))
        with pytest.raises(ForwardValidationError):
            ind.IndustrialGasForward(contract=gas_contract, gas="nitrogen", mode="pipeline")
        forward = ind.IndustrialGasForward(
            contract=gas_contract, gas="nitrogen", mode="pipeline", capacity=(cap,),
            charges=ind.GasSupplyCharges(facility_charge=1000, capacity_rate=10, excess_price=D(".5")))
        bill = forward.monthly_statement(usage=q(80000, "m^3"), unit_price=D(".2"),
                                         period_start=date(2027, 4, 1), period_end=date(2027, 5, 1))
        # 30 days x 24 h x 100 = 72,000 m^3 within capacity; 8,000 excess.
        assert bill.excess_quantity == q(8000, "m^3")
        assert (bill.facility.amount, bill.capacity.amount, bill.usage.amount, bill.excess.amount) == (
            1000, 1000, 14400, 4000)
        assert bill.total.amount == 20400

    def test_construction_materials(self) -> None:
        forward = ind.ConstructionMaterialForward(
            contract=contract(), material="cement", standard_reference="EN 197-1 CEM I 42.5R",
            sites=("SiteA", "SiteB"), haulage={"SiteA": 12}, call_off=ind.OrderTerms(minimum_order=q(20)))
        assert forward.site_adjustment("SiteA").amount == 12 and forward.site_adjustment("SiteB") is None
        assert len(forward.call_off_problems("SiteC", q(10), ordered_on=date(2027, 3, 1),
                                             delivery_date=date(2027, 7, 1))) == 3
        with pytest.raises(ForwardValidationError):
            ind.ConstructionMaterialForward(contract=contract(), material="cement", standard_reference="EN",
                                            sites=("SiteA",), haulage={"SiteZ": 5})

    def test_forestry(self) -> None:
        forward = ind.TimberForward(contract=contract(unit="m^3", quote="USD/m^3"), product="lumber",
                                    species=("spruce", "pine"), grade="C24", maximum_moisture=D(".2"),
                                    chain_of_custody=("FSC",))
        assert forward.tally_volume({ind.PieceSize(50, 200, D("4.8")): 100}) == q(D("4.8"), "m^3")
        assert forward.delivery_problems(species="pine", grade="C24", moisture=".18", certificates=["FSC"]) == ()
        assert len(forward.delivery_problems(species="oak", grade="C16", moisture=".25")) == 4

    def test_pulp_and_paper(self) -> None:
        pulp = ind.PulpAndPaperForward(contract=contract(), product="pulp", grade="NBSK")
        assert pulp.air_dry_tonnes(q(100), moisture=".1") == q(100)
        assert pulp.air_dry_tonnes(q(100), moisture=".19") == q(90)
        board = ind.PulpAndPaperForward(contract=contract(), product="packaging", grade="kraftliner",
                                        grammage_range=(125, 135))
        assert board.grammage_problem(130) is None and board.grammage_problem(140)
        with pytest.raises(ForwardValidationError):
            ind.PulpAndPaperForward(contract=contract(), product="pulp", grade="NBSK", grammage_range=(1, 2))

    def test_water(self) -> None:
        water_contract = contract(commodity="H2O", unit="m^3", quote="USD/m^3")
        schedule = monthly_schedule({(2027, 3): 1000, (2027, 4): 1000}, "m^3")
        forward = ind.WaterForward(contract=water_contract, delivery_point="Offtake-7",
                                   supply=ind.SupplyProgramme(schedule=schedule))
        drought = ind.WaterRestriction(restriction_id="R1", start=date(2027, 4, 10), end=date(2027, 6, 1),
                                       allowed_fraction=D(".7"), authority_reference="Order 12")
        march, april = forward.period_obligations([drought])
        assert march.deliverable == q(1000, "m^3") and march.restrictions == ()
        assert (april.scheduled, april.deliverable, april.restrictions) == (q(1000, "m^3"), q(700, "m^3"), ("R1",))
        with pytest.raises(ForwardValidationError):
            ind.WaterForward(contract=water_contract, delivery_point="Offtake-7")

    def test_recycled_materials(self) -> None:
        forward = ind.RecycledMaterialForward(contract=contract(), product="recycled_plastic", grade_code="PET-B",
                                              source="post_consumer", maximum_contamination=D(".05"),
                                              minimum_recycled_content=D(".9"))
        load = forward.assess_load(q(100), contamination=".02", source="post_consumer", recycled_content=".95")
        assert (load.payable, load.rejectable, load.problems) == (q(98), False, ())
        bad = forward.assess_load(q(100), contamination=".08", source="post_industrial")
        assert bad.rejectable and len(bad.problems) == 3
