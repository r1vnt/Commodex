"""Synthetic agricultural contracts using externally supplied quality and purchase terms."""

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal as D

import pytest

from commodex.core.units import Q_
from commodex.core.units.composition import ElementComposition
from commodex.instruments.spot import (
    CommodityReference, GradeReference, LocationReference, MissingSpotInputError, PartyReference,
    QuantityTerms, SpecificationReference, SpotContract, SpotDeliveryTerms, SpotInstrument,
    SpotSettlementTerms, SpotValidationError,
)
from commodex.instruments.spot import agriculture as a
from commodex.instruments.spot.contracts import (
    AuctionResult, BilateralTerms, TenderAward, WarehouseReceiptTransfer, fixed_price,
)
from commodex.instruments.spot.quantities import record_quantity
from commodex.instruments.spot.references import InstrumentReference

NOW = datetime(2027, 1, 1, tzinfo=UTC)


def contract(name, unit="kg", pricing=None):
    return SpotContract(
        instrument=SpotInstrument(
            instrument_id=name, contract_id="EXAMPLE", specification=SpecificationReference(specification_id="SPEC"),
            commodity=CommodityReference(commodity_id=name), contract_type="physical", trade_date=NOW.date(),
            quantity_terms=QuantityTerms(quantity=100, unit=unit, basis="fixed"),
            pricing_terms=pricing or fixed_price(10, currency="USD", quotation_unit=f"USD/{unit}"),
            delivery_terms=SpotDeliveryTerms(delivery_mechanism="truck"),
            settlement_terms=SpotSettlementTerms(settlement_method="physical_delivery", settlement_currency="USD"),
        ),
        parties=BilateralTerms(buyer=PartyReference(party_id="BUY"), seller=PartyReference(party_id="SELL")),
    )


def weight(value, key="SCALE"):
    return record_quantity(value, "kg", stage="delivered", record_id=key, source="S",
                           observed_at=NOW, method="weighbridge", basis="gross")


def test_grain_evidence_and_dockage():
    limits = {"moisture_pct": a.QualityThreshold(max_value=14),
              "protein_pct": a.QualityThreshold(min_value=11)}
    terms = a.AgriculturalTerms(crop_year="2026/27", harvest_year=2026, origins=["REGION"], variety="A",
                                cleaning_deduction_pct="2", limits=limits, organic_certificates=["ORG"],
                                sustainability_certificates=["SUS"], sampling_reference="SAMPLE",
                                identity_preservation_reference="IP", inspection_reference="INSP",
                                packaging="bulk", lot_id="LOT")
    limits.clear()
    grain = a.GrainSpot(contract=contract("WHEAT"), grain="wheat", grades=[GradeReference(grade_id="A")],
                        purchase_methods=["farm_gate", "direct_producer"], terms=terms, origin="REGION",
                        assay=a.GrainAssay(name="SPEC", grain="wheat", bushel_weight_lb=60),
                        quality=a.WheatQualitySpec(moisture_pct=D(14), protein_pct=D(12)))
    assert grain.inspect_lot().status == "insufficient_information"
    evidence = dict(certificates=["ORG", "SUS"], evidence=["SAMPLE", "INSP", "IP"])
    assert grain.inspect_lot(**evidence).status == "compliant"
    assert replace(grain, origin="OTHER").inspect_lot(**evidence).status == "non_compliant"
    assert replace(grain, quality=a.CropQuality(moisture_pct=15)).inspect_lot(**evidence).status == "non_compliant"
    assert grain.terms.clean_mass(Q_(D(100), "kg")).magnitude == 98
    assert grain.bushels(Q_(D(600), "lb")) == 10
    result = grain.adjusted_weight(weight(100), base_moisture_pct=0, allow_moisture_gain=False, target_unit="kg")
    assert result.value == 86
    with pytest.raises(SpotValidationError):
        replace(grain, grain="corn")


def test_grain_damage_and_substitution():
    terms = a.AgriculturalTerms(limits={"damaged_kernels_pct": a.QualityThreshold(max_value=2),
                                         "test_weight_lb_per_bu": a.QualityThreshold(min_value=50)},
                               substitution=a.QualitySubstitutionRule(
                                   allowed=True, substitute_grades=[a.QualitySubstitutionGrade(grade_id="B")]))
    corn = a.GrainSpot(contract=contract("CORN"), grain="corn", terms=terms,
                       quality=a.CornQualitySpec(moisture_pct=12, damaged_kernels_pct=1))
    assert corn.inspect_lot().status == "insufficient_information"
    with pytest.raises(ValueError):
        terms.substitute("B")
    assert terms.substitute("B", buyer_consented=True).grade_id == "B"


def test_purchase_evidence_and_receipt():
    base = contract("COFFEE")
    with pytest.raises(MissingSpotInputError):
        a.CoffeeSpot(contract=base, species="Arabica", purchase_methods=["auction"])
    args = dict(award_id="A", instrument=InstrumentReference(instrument_id="COFFEE"), winner=base.parties.buyer,
                quantity=100, unit="kg", currency="USD", quotation_unit="USD/kg", price=10)
    auction = AuctionResult(auction_id="AU", **args)
    coffee = a.CoffeeSpot(contract=replace(base, award=auction), species="Arabica", origin="REGION",
                          purchase_methods=["processor", "auction", "delivered_to_mill"],
                          quality=a.CoffeeQualitySpec(screen_size=16, moisture_pct=11))
    assert coffee.quality.screen_aperture_mm == D("6.35")
    award = TenderAward(tender_id="T", tender_type="sales", **args)
    exported = replace(coffee, contract=replace(base, award=award), purchase_methods=["export_tender", "vessel"])
    assert exported.contract.award == award
    instrument = replace(base.instrument, contract_type="warehouse_receipt", delivery_terms=SpotDeliveryTerms(),
                         settlement_terms=SpotSettlementTerms(settlement_method="title_transfer"))
    receipt = WarehouseReceiptTransfer(warehouse=LocationReference(location_id="W"), receipt_id="R", title_reference="D")
    stored = replace(coffee, contract=replace(base, instrument=instrument, transfer=receipt),
                     purchase_methods=["warehouse_receipt"])
    assert stored.contract.transfer == receipt


def test_oils_and_feed():
    seed = a.OilseedSpot(contract=contract("RAPE"), seed="rapeseed",
                         quality=a.CropQuality(oil_content_pct=40, foreign_material_pct=1))
    assert seed.contained_oil(Q_(D(100), "kg")).magnitude == 40
    oil = a.VegetableOilSpot(contract=contract("OIL", "liter"), oil="palm",
                             assay=a.VegetableOilAssay(name="LAB", commodity="palm", density=Q_(D(900), "kg/m^3")))
    assert oil.mass_at_reference_conditions(Q_(D(10), "liter")).to("kg").magnitude == 9
    feed = a.FeedSpot(contract=contract("FEED"), product="meal", assay=a.AnimalFeedAssay(
        name="LAB", commodity="protein-meal", composition=ElementComposition({"protein": D(".45")})))
    assert feed.nutrient_mass(Q_(D(100), "kg"), nutrient="protein", mass_basis="dry").magnitude == 45


@pytest.mark.parametrize("unit, expected", [("kg", D("29")), ("liter", D("29.87"))])
def test_milk_components(unit, expected):
    quality = a.MilkQualitySpec(butterfat_pct=4, protein_pct=3, lactose_pct=5, density_kg_per_m3=1030)
    rates = {"butterfat": Q_(D(5), "USD/kg"), "protein": Q_(D(3), "USD/kg")}
    terms = a.milk_component_price(quality, rates, currency="USD", milk_unit=unit)
    milk = a.DairySpot(contract=contract("MILK", unit, terms), product="milk", quality=quality)
    assert milk.resolve_price(payable_quantity=100, quantity_unit=unit).consideration.amount == expected
    with pytest.raises(SpotValidationError):
        a.milk_component_price(quality, {**rates, "milk_solids": Q_(1, "USD/kg")}, currency="USD", milk_unit=unit)


def test_live_and_carcass():
    cattle = a.LivestockSpot(contract=contract("BEEF"), species="cattle", headcount=2,
                             live_weight=weight(1000), carcass_weight=weight(560, "CARCASS"))
    assay = a.LivestockDairyAssay(name="SPEC", category="cattle", dressing_pct=55)
    assert cattle.carcass_equivalent(assay).to("kg").magnitude == 550
    assert cattle.carcass_weight.value == 560
    with pytest.raises(SpotValidationError):
        replace(cattle, headcount=D("1.5"))


def test_fibres_and_rubber():
    wool = a.WoolSpot(contract=contract("WOOL"), greasy_weight=weight(100),
                      quality=a.WoolQualitySpec(micron_diameter_um=20, vegetable_matter_pct=3, clean_yield_pct=65))
    assert wool.clean_weight(target_unit="kg").magnitude == 65
    cotton = a.CottonSpot(contract=contract("COTTON"), quality=a.CottonQualitySpec(
        staple_length_mm=30, micronaire=D("4.1"), strength_gpt=30, moisture_regain_pct=10))
    assert cotton.invoice_weight(Q_(D(110), "kg"), standard_regain_pct=5, target_unit="kg").magnitude == 105
    assert a.RubberSpot(contract=contract("RUBBER"), form="sheet").form == "sheet"


def test_seafood_sugar_and_speciality():
    fish = a.SeafoodSpot(contract=contract("FISH"), species="cod", size_grade="L", weight=weight(100),
                         preservation="frozen", origin="A")
    assert fish.net_from_glazed(a.SeafoodAssay(name="LAB", species_group="finfish", glaze_pct=10)).to("kg").magnitude == 90
    sugar = a.SugarSpot(contract=contract("SUGAR"), product="raw",
                        quality=a.SugarQualitySpec(polarisation_deg_z=96, icumsa_colour_iu=800))
    assert sugar.equivalent_weight(Q_(D(100), "kg"), reference_pol_deg_z=96, target_unit="kg").magnitude == 100
    cocoa = a.CocoaSpot(contract=contract("COCOA"), quality=a.CocoaQualitySpec(
        bean_count_per_100g=95, fermentation_pct=80, fat_content_pct=50, moisture_pct=7))
    assert cocoa.quality.moisture_pct == 7
    assert a.SpecialitySpot(contract=contract("TEA"), name="Green tea", product="tea").product == "tea"
