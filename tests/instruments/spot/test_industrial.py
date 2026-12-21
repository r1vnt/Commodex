"""Synthetic industrial lots with externally supplied specifications."""

from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import pytest

from commodex.core.units import Q_
from commodex.core.units.composition import ElementComposition, GasComposition
from commodex.core.units.reference_conditions import GasReferenceConditions
from commodex.core.units.thermodynamics import builtin_gas_backend
from commodex.instruments.spot import (
    CommodityReference, LocationReference, MissingSpotInputError, PartyReference,
    QuantityTerms, SpecificationReference, SpotContract, SpotDeliveryTerms, SpotInstrument,
    SpotSettlementTerms, SpotValidationError, industrial as i,
)
from commodex.instruments.spot.contracts import BilateralTerms, fixed_price
from commodex.instruments.spot.delivery import DeliveryLocations


def contract(name, unit="kg", method="truck", settlement="physical_delivery", basis="fixed"):
    return SpotContract(
        instrument=SpotInstrument(
            instrument_id=name, contract_id="EXAMPLE", specification=SpecificationReference(specification_id="SPEC"),
            commodity=CommodityReference(commodity_id=name), contract_type="physical", trade_date=date(2027, 1, 1),
            quantity_terms=QuantityTerms(quantity=100, unit=unit, basis=basis),
            pricing_terms=fixed_price(10, currency="USD", quotation_unit=f"USD/{unit}"),
            delivery_terms=SpotDeliveryTerms(delivery_mechanism=method),
            settlement_terms=SpotSettlementTerms(settlement_method=settlement, settlement_currency="USD"),
        ),
        parties=BilateralTerms(buyer=PartyReference(party_id="BUY"), seller=PartyReference(party_id="SELL")),
    )


def test_specifications():
    labels = ["SUPPLIER-CLASS"]
    terms = i.IndustrialTerms(
        physical_form="powder", packaging="bag", moisture_fraction=D(".1"),
        composition=ElementComposition({"Cu": D(".2")}), particle_size=i.IndustrialMeasure(1, "mm"),
        viscosity=i.IndustrialMeasure(2, "Pa*s"), hazard_classifications=labels, quality_certificates=["CERT"],
        conditions=i.QuantityReferenceConditions(temperature=300, temperature_unit="K", pressure=100, pressure_unit="kPa"),
    )
    labels.clear()
    assert terms.hazard_classifications == ("SUPPLIER-CLASS",)
    assert terms.check_certificates(None) == "insufficient_information"
    assert terms.check_certificates(["CERT"]) == "compliant"
    for change in (dict(purity_fraction=2), dict(moisture_fraction=-1), dict(viscosity=i.IndustrialMeasure(1, "kg")),
                   dict(particle_size=i.IndustrialMeasure(1, "s"))):
        with pytest.raises(SpotValidationError):
            replace(terms, **change)


def test_chemical_and_aromatic():
    spot = i.ChemicalSpot(contract=contract("ALKALI"), product="alkali")
    with pytest.raises(MissingSpotInputError):
        spot.active_mass(Q_(100, "kg"))
    solution = i.ChemicalSolutionAssay(name="LAB", solute_formula="NaOH", active_mass_fraction=D(".5"))
    assert replace(spot, assay=solution).active_mass(Q_(D(100), "kg")).to("kg").magnitude == 50
    aromatic = i.PetrochemicalSpot(
        contract=contract("AROMATIC"), product="aromatic", terms=i.IndustrialTerms(purity_fraction=D(".99")),
        assay=i.PetrochemAssay(name="LAB", formula="C6H6", molecular_weight_g_per_mol=78,
                               density_kg_per_m3=880, reference_temp_c=15, purity_pct=99,
                               thermal_expansion_coeff_per_c=0.001),
    )
    assert aromatic.observed_mass(Q_(D(1), "m^3"), observed_temperature=15).to("kg").magnitude == 880
    with pytest.raises(SpotValidationError):
        replace(aromatic, terms=i.IndustrialTerms(purity_fraction=D(".9")))


def test_plastic_and_recovery():
    feed = Q_(D(100), "kg")
    plastic = i.PlasticSpot(contract=contract("PE"), polymer="PE", assay=i.PolymerAssay(name="LAB", polymer="PE"))
    assert plastic.pellet_mass(feed, process_yield_fraction=D(".8")).to("kg").magnitude == 80
    with pytest.raises(SpotValidationError):
        replace(plastic, polymer="PVC")
    recovered = i.RecycledMaterialSpot(
        contract=contract("REC"), product="recycled_plastic",
        assay=i.RecycledPolymerAssay(name="LAB", polymer="PE", contamination_fraction=D(".1"),
                                     wash_recovery_fraction=D(".8"), melt_recovery_fraction=D(".75")),
    )
    assert recovered.recovered_mass(feed).to("kg").magnitude == 54
    with pytest.raises(SpotValidationError):
        replace(recovered, recovery_fraction=D(".5"))
    paper = replace(recovered, product="recovered_paper", assay=i.PaperAssay(
        name="LAB", commodity="occ", pulping_recovery_fraction=D(".7")))
    assert paper.recovered_mass(feed).to("kg").magnitude == 70
    other = replace(recovered, product="industrial_recyclable", assay=None)
    with pytest.raises(MissingSpotInputError):
        other.recovered_mass(feed)
    assert replace(other, recovery_fraction=D(".3")).recovered_mass(feed).to("kg").magnitude == 30


def test_nutrients_and_clinker():
    urea = i.FertiliserSpot(contract=contract("UREA"), product="urea", assay=i.FertilizerAssay(name="LAB", n_pct=46))
    assert urea.nutrient_mass(Q_(D(1), "tonne"), nutrient="N").to("kg").magnitude == 460
    cement = i.ConstructionMaterialSpot(contract=contract("CEMENT"), product="cement",
                                        assay=i.CementClinkerAssay(name="LAB", clinker_fraction=D(".8")))
    assert cement.assay.clinker_from_cement(Q_(D(100), "kg")).to("kg").magnitude == 80
    with pytest.raises(SpotValidationError):
        replace(cement, product="aggregate")


def test_gas():
    gas = i.IndustrialGasSpot(
        contract=contract("NITROGEN"), gas="nitrogen",
        assay=i.IndustrialGasAssay(
            name="LAB", gas_composition=GasComposition({"N2": 1}),
            reference=GasReferenceConditions.from_standard("iso15", compressibility_factor=D(1)),
            backend=builtin_gas_backend("ideal", temperature_range=(Q_(270, "K"), Q_(400, "K")),
                                        pressure_range=(Q_(50000, "Pa"), Q_(200000, "Pa"))),
        ),
    )
    mass = gas.mass_at_reference_conditions(Q_(D(10), "m^3"))
    assert float(gas.assay.mass_to_gas_volume(mass).to("m^3").magnitude) == pytest.approx(10)
    with pytest.raises(SpotValidationError):
        replace(gas, gas="helium")
    with pytest.raises(SpotValidationError):
        replace(gas, terms=i.IndustrialTerms(conditions=i.QuantityReferenceConditions(pressure=2, pressure_unit="bar")))


def test_forest_products():
    logs = i.ForestrySpot(contract=contract("LOGS"), product="logs",
                          assay=i.TimberAssay(name="LAB", commodity="sawlogs", lumber_recovery_fraction=D(".6")))
    assert logs.sawn_volume(Q_(D(10), "m^3")).to("m^3").magnitude == 6
    pulp = i.PulpAndPaperSpot(contract=contract("PULP"), product="pulp",
                              assay=i.PulpLumberAssay(name="LAB", product_type="pulp", moisture_pct=10))
    assert pulp.air_dry_mass(Q_(D(10), "tonne")).magnitude == 10
    board = i.PulpAndPaperSpot(contract=contract("BOARD"), product="packaging", assay=i.PaperAssay(
        name="LAB", commodity="containerboard", basis_weight=Q_(D(".2"), "kg/m^2")))
    assert board.sheet_mass(Q_(D(100), "m^2")).to("kg").magnitude == 20


def test_water_supply():
    water = i.WaterSpot(contract=contract("WATER", "m^3", "pipeline"), mechanism="pipeline",
                        assay=i.WaterAssay(name="LAB", salinity_mass_fraction=D(".01")))
    locations = DeliveryLocations(commercial=LocationReference(location_id="P"))
    assert water.delivery_obligation(locations=locations, obligation_id="O", mode="continuous")
    with pytest.raises(SpotValidationError):
        water.delivery_obligation(locations=locations, mechanism="registry", obligation_id="O")


@pytest.mark.parametrize("method,settlement,unit", [
    ("registry", "physical_delivery", "m^3"), ("book_entry", "physical_delivery", "kg"),
    ("truck", "title_transfer", "kg"), ("truck", "physical_delivery", "MWh"),
])
def test_water_excludes_rights(method, settlement, unit):
    with pytest.raises(SpotValidationError):
        i.WaterSpot(contract=contract("WATER", unit, method, settlement), mechanism=method)
