"""Synthetic physical metal contracts and independently calculated settlement cases."""

from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest

from commodex.core.units import Q_
from commodex.instruments.observables.types import ObservableReference, Observation, ObservationKey, ObservationValue
from commodex.instruments.specifications.quantity.lot_size import LotSizeSpecification
from commodex.instruments.spot import (
    CommodityReference, GradeReference, LocationReference, MissingSpotInputError, PartyReference,
    QuantityTerms, SpecificationReference, SpotContract, SpotDeliveryTerms, SpotInstrument,
    SpotSettlementTerms, SpotValidationError,
)
from commodex.instruments.spot import metals as m
from commodex.instruments.spot.contracts import BilateralTerms, fixed_price
from commodex.instruments.spot.delivery import DeliveryLocations
from commodex.instruments.spot.pricing import PriceFixing, resolve_spot_price


def contract(name, unit="kg", method="truck"):
    return SpotContract(
        instrument=SpotInstrument(
            instrument_id=name, contract_id="EXAMPLE", specification=SpecificationReference(specification_id="SPEC"),
            commodity=CommodityReference(commodity_id=name), contract_type="physical", trade_date=date(2027, 1, 1),
            quantity_terms=QuantityTerms(quantity=100, unit=unit, basis="fixed"),
            pricing_terms=fixed_price(10, currency="USD", quotation_unit=f"USD/{unit}"),
            delivery_terms=SpotDeliveryTerms(delivery_mechanism=method),
            settlement_terms=SpotSettlementTerms(settlement_method="physical_delivery", settlement_currency="USD"),
        ),
        parties=BilateralTerms(buyer=PartyReference(party_id="BUY"), seller=PartyReference(party_id="SELL")),
    )


def assay(stage="final"):
    return m.ConcentrateAssay(
        assay_id="LAB", lot_id="LOT", stage=stage, moisture_fraction="0.1",
        composition=m.ElementComposition({"Cu": D(".25"), "Ag": D(".001"), "As": D(".007")}),
    )


def test_multi_metal_invoice():
    spot = m.ConcentrateSpot(
        contract=contract("CONC", "tonne"), lot_id="LOT", treatment_charge_per_dry_tonne=10,
        components=[
            m.PayableComponent(component="Cu", payable_fraction=".96", refining_charge_per_payable_tonne=50),
            m.PayableComponent(component="Ag", payable_fraction=".8", refining_charge_per_payable_tonne=1000),
        ],
        impurity_penalties=[m.ImpurityPenalty("As", D(".005"), Q_(D(5), "USD/tonne"))],
    )
    prices = {"Cu": Q_(D(8000), "USD/tonne"), "Ag": Q_(D(500), "USD/kg")}
    report = assay()
    result = spot.settle(report, wet_tonnes=100, prices=prices)
    assert result.dry_tonnes == 90
    assert result.settlement.payable_kg == {"Cu": 21600, "Ag": 72}
    assert result.settlement.gross_value.magnitude == 208800
    # TC 900, copper RC 1080, silver RC 72 and arsenic penalty 90.
    assert result.settlement.deductions.magnitude == 2142
    assert result.settlement.net_value.magnitude == 206658
    with pytest.raises(MissingSpotInputError):
        spot.settle(report, wet_tonnes=100, prices={"Cu": prices["Cu"]})
    with pytest.raises(SpotValidationError):
        spot.settle(replace(report, lot_id="OTHER"), wet_tonnes=100, prices=prices)


def test_deduction_rules_and_assay_stages():
    component = m.PayableComponent(component="Cu", payable_fraction=".96", deduction_fraction=".02")
    spot = m.ConcentrateSpot(contract=contract("CONC", "tonne"), lot_id="LOT", components=[component])
    args = dict(wet_tonnes=100, prices={"Cu": Q_(D(8), "USD/kg")})
    original = assay("provisional")
    with pytest.raises(SpotValidationError):
        spot.settle(original, **args)
    result = spot.settle(original, provisional=True, **args)
    assert result.settlement.payable_kg["Cu"] == 20700
    final = replace(original, assay_id="LAB2", stage="final", supersedes="LAB")
    fixed = replace(spot, components=[replace(component, deduction_rule="before_payability")])
    assert fixed.settle(final, **args).settlement.payable_kg["Cu"] == 19872
    threshold = replace(spot, components=[replace(component, threshold_fraction=".26")])
    assert threshold.settle(final, **args).settlement.payable_kg["Cu"] == 0
    assert result.assay.stage == "provisional"


def test_allocated_and_account_claims():
    bar = m.BullionBar(bar_id="BAR", gross_weight=m.MetalMass(100, "troy_ounce"),
                       assay=m.BullionAssay(name="LAB", primary_metal="Au", fineness=.995, payable_factor=.9))
    allocated = m.PreciousMetalSpot(contract=contract("GOLD", "troy_ounce", "allocated_bullion"),
                                    metal="Au", account_type="allocated", bars=[bar])
    assert allocated.fine_weight().magnitude == D("99.5")
    with pytest.raises(SpotValidationError):
        replace(allocated, bars=[bar, bar])
    with pytest.raises(SpotValidationError):
        replace(allocated, account_type="unallocated", account_reference="ACC")
    claim = m.PreciousMetalSpot(contract=contract("GOLD", "troy_ounce", "unallocated_bullion"),
                                metal="Au", account_type="unallocated", account_reference="ACC")
    with pytest.raises(MissingSpotInputError):
        claim.fine_weight()
    locations = DeliveryLocations(commercial=LocationReference(location_id="VAULT"))
    with pytest.raises(SpotValidationError):
        claim.delivery_obligation(locations=locations, obligation_id="O", mechanism="warehouse_collection")
    obligation = claim.delivery_obligation(locations=locations, obligation_id="O", mechanism="unallocated_bullion")
    assert obligation.state.mode == "entitlement"
    assert obligation.state.metadata.attributes["bullion_account_reference"] == "ACC"
    vault = allocated.delivery_obligation(locations=locations, obligation_id="V", mechanism="allocated_bullion")
    assert vault.state.metadata.attributes["bar_ids"] == ("BAR",)


def test_quoted_premium():
    fixing = PriceFixing(name="GOLD", reference=ObservableReference(observable_id="XAU"),
                         key=ObservationKey(observation_date=date(2027, 1, 1)))
    now = datetime(2027, 1, 2, tzinfo=UTC)
    terms = m.bullion_premium(fixing, "1.25", currency="USD", quotation_unit="USD/troy_ounce")
    observation = Observation(
        observation_id="F", observable_reference=fixing.reference, observation_key=fixing.key,
        value=ObservationValue(value_type="decimal", value=D("2000"), unit="USD/troy_ounce", currency="USD"),
        status="final", published_at=now,
    )
    result = resolve_spot_price(terms, observations=[observation], as_of=now)
    assert result.unit_price == D("2001.25")


def test_grades_warehouse_and_steel():
    warehouse = LocationReference(location_id="STORE")
    copper = m.BaseMetalSpot(contract=contract("CU", method="warehouse"), shape="cathode", metal="copper",
                            warehouse=warehouse, grades=[GradeReference(grade_id="A", commodity_id="CU")])
    with pytest.raises(SpotValidationError):
        copper.delivery_obligation(locations=DeliveryLocations(commercial=LocationReference(location_id="OTHER")),
                                   obligation_id="O", mechanism="warehouse_collection")
    steel = m.FerrousMetalSpot(contract=contract("STEEL"), product="coil", metallurgy_reference="SPEC",
                               dimensions=[("thickness", "1.5", "mm")])
    assert steel.dimensions[0][1] == D("1.5")
    with pytest.raises(SpotValidationError):
        replace(steel, dimensions=[("width", 20, "kg")])


def test_ore_and_scrap():
    ore = m.OreSpot(contract=contract("ORE"), assay=m.OreAssay(
        name="LAB", primary_element="Fe", grade_pct=60, moisture_pct=10, impurities_pct={"Si": 2}))
    wet = Q_(D(100), "wmt")
    assert ore.dry_weight(wet).magnitude == 90
    assert ore.impurity_mass(wet, element="Si").magnitude == D("1.8")
    scrap = m.ScrapSpot(contract=contract("SCRAP"), ferrous=False, assay=m.MetalScrapAssay(
        name="LAB", scrap_grade="A", composition=m.ElementComposition({"Cu": D(".8")}),
        recovery_fractions={"Cu": D(".75")}))
    assert scrap.recovered_mass(Q_(D(100), "kg"), component="Cu", mass_basis="dry").to("kg").magnitude == 60


def test_specialist_materials():
    minor = m.MinorMetalSpot(contract=contract("IN"), form="ingot", purity_fraction=".999",
                             lot_size=LotSizeSpecification(model="fixed_quantity", amount=20, unit="kg"))
    assert minor.lot_size.resolve().magnitude == 20
    battery = m.BatteryMetalSpot(contract=contract("LI"), chemical_form="carbonate",
                                 assay=m.BatteryMaterialAssay(name="LAB", active_metal="Li", active_metal_pct=18))
    assert battery.assay.active_metal_pct == 18
    rare = m.RareEarthSpot(contract=contract("RE"), basis="oxide", purity_fraction=".99",
                           assay=m.RareEarthAssay(name="LAB", oxide_fractions={"Nd2O3": D(".6")}))
    assert rare.contained_mass(Q_(D(100), "kg"), component="Nd2O3", mass_basis="dry").magnitude == 60


def test_individual_lot():
    gems = m.GemstoneSpot(contract=contract("DIAMOND", "carat"), lot_id="LOT", carats=100,
                          quality_reference="QUALITY", certificate_references=["CERT"], stone_ids=["A", "B"])
    assert gems.weight.to("gram").magnitude == 20
    with pytest.raises(SpotValidationError):
        replace(gems, stone_ids=["A", "A"])
