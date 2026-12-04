"""Shared assay adapters, physical balances, and generated API contracts."""
from dataclasses import dataclass, replace
from decimal import Decimal as D
from types import SimpleNamespace
import pytest
from commodex.core.units import Q_
from commodex.core.units.assays.base import (
    MaterialSpec, MaterialSpecification, ElementRecoveryEngine, beneficiated_mass,
    material_spec_from_assay, fractions, settle_concentrate, convert_specification,
    _agricultural_families_AgriculturalFamilyAssay as AgriculturalFamily,
)
from commodex.core.units.composition import ElementComposition, MaterialComposition, MaterialProperties
from commodex.core.units.processing import ProcessingSpecification
from commodex.core.units.heat_content import HeatContentAssay
from commodex.core.units.provenance import ConversionClassification
from tests.core.units._family_contracts import specimens


def specimen(name):
    return next(x for x in specimens() if type(x).__name__ == name)


def measured(**kwargs):
    values=dict(name='feed',composition=ElementComposition({'Cu':D('.5')}),
                recovery_fractions={'Cu':D('.8')},payable_fractions={'Cu':D('.9')})
    values.update(kwargs)
    return MaterialSpecification(**values)


def test_primitive_and_structural_adapters_preserve_available_evidence():
    properties=MaterialProperties(density=Q_(D(900),'kg/m^3'))
    assert material_spec_from_assay(properties).properties is properties
    composition=MaterialComposition({'Cu':D('.5')},moisture_fraction=D('.1'))
    assert material_spec_from_assay(composition).composition is composition
    class DecliningAdapter:
        name='structural fallback'
        density_kg_per_m3=900
        def to_material_spec(self): return None
    assert material_spec_from_assay(DecliningAdapter()).properties.density.magnitude==900
    structural=SimpleNamespace(name='inconsistent metadata',density_kg_per_m3=900,bulk_density_kg_per_m3=1000,moisture_pct=100,purity_pct=110)
    adapted=material_spec_from_assay(structural)
    assert adapted.properties.density is None
    assert adapted.properties.bulk_density.magnitude==1000
    assert adapted.properties.moisture is None and adapted.properties.purity is None


def test_ore_adapter_handles_rounding_excess_and_petcoke_retains_sulphur():
    ore=replace(specimen('OreAssay'),grade_pct=60,impurities_pct={'Si':40.0000000005})
    assert not material_spec_from_assay(ore).composition.impurities
    coke=specimen('PetcokeAssay')
    assert material_spec_from_assay(coke).composition.impurities['S']==D(str(coke.sulphur_db_pct))/100
    from commodex.core.units.assays.energy.petcoke import PetcokeAssay
    calcined=PetcokeAssay.calcined_anode_grade()
    adapted=material_spec_from_assay(calcined)
    assert adapted.composition.impurities['S']==D(str(calcined.sulphur_db_pct))/100
    assert 'fixed_carbon' not in adapted.composition.components
    assert calcined.fixed_carbon_db_pct==100-calcined.volatile_matter_db_pct-calcined.ash_db_pct


def test_processing_adapters_validate_declared_type():
    @dataclass(frozen=True,slots=True,kw_only=True)
    class DeclaredProcessing(MaterialSpecification):
        processing: object=None
    with pytest.raises(TypeError): material_spec_from_assay(DeclaredProcessing(name='bad',processing=object()))
    with pytest.raises(TypeError): AgriculturalFamily(name='bad',commodity='grain',processing=object())


def test_recovery_engine_requires_measured_composition_and_invertible_stage():
    with pytest.raises(TypeError): ElementRecoveryEngine({})
    with pytest.raises(TypeError): fractions([], 'recoveries')
    with pytest.raises(ValueError): measured(composition=None)
    engine=ElementRecoveryEngine(ElementComposition({'Cu':D('.5')}),recovery_fractions={'Cu':D(0)})
    with pytest.raises(ValueError): engine.feed_required(Q_(1,'kg'),component='Cu',stage='unknown')
    with pytest.raises(ValueError): engine.feed_required(Q_(1,'kg'),component='Cu')
    assert engine.contained_masses(Q_(D(2),'kg'))['Cu'].magnitude==1
    from commodex.core.units.assays.metals.critical_minerals import ExplorationBrineAssay
    brine=ExplorationBrineAssay(name='brine',concentrations={'Li':Q_(D(1),'kg/m^3')})
    with pytest.raises(AttributeError): brine.concentrations._unit='g/l'


def test_beneficiation_cannot_create_feed_or_invert_zero_grade():
    for grade in [D(0),D('.1')]:
        with pytest.raises(ValueError): beneficiated_mass(measured(),Q_(D(1),'kg'),component='Cu',target_fraction=grade,recovery_fraction=D(1))


def test_settlement_requires_currency_prices_and_valid_charges():
    engine=measured().recovery_engine
    for currency,prices in [('kg',{'Cu':Q_(1,'USD/kg')}),('USD',{})]:
        with pytest.raises(ValueError): settle_concentrate(engine,Q_(1,'kg'),prices,currency=currency)
    with pytest.raises(ValueError): settle_concentrate(engine,Q_(1,'kg'),{'Cu':Q_(1,'USD/kg')},currency='USD',refining_charges={'Zn':Q_(1,'USD/kg')})
    with pytest.raises(TypeError): settle_concentrate(engine,Q_(1,'kg'),{'Cu':Q_(1,'USD/kg')},currency='USD',impurity_penalties=[object()])


def test_heat_adapters_fill_density_and_convert_same_thermal_dimension():
    heat=HeatContentAssay(name='heat',gcv=Q_(D(30),'MJ/kg'),ncv=Q_(D(25),'MJ/kg'),density=Q_(D(900),'kg/m^3'))
    assert measured(heat_content=heat).as_heat_content().density==heat.density
    assert measured(heat_content=heat).convert_quantity(Q_(D(1),'MJ'),'kJ').magnitude==1000
    assert measured().as_heat_content(gcv=Q_(D(30),'MJ/kg')).gcv.magnitude==30
    with pytest.raises(ValueError): measured(density=Q_(D(900),'kg/m^3')).convert_quantity(Q_(1,'contained_metal_tonne'),'m^3')
    with pytest.raises(ValueError): measured().convert_quantity(Q_(1,'contained_metal_tonne'),'payable_metal_tonne')


def test_agricultural_package_and_product_requirements_and_balances():
    bare=AgriculturalFamily(name='grain',commodity='grain',moisture_fraction=D('.1'))
    with pytest.raises(ValueError): bare.packages_to_mass(1)
    with pytest.raises(ValueError): bare.moisture_adjusted_price(Q_(D(1),'USD/kg'),target_moisture_fraction=D('.1'),handling_loss_fraction=D(1))
    for method,kwargs in [('product_mass',{'product':'meal'}),('feedstock_required',{'product':'meal'}),('all_product_masses',{})]:
        with pytest.raises(ValueError): getattr(bare,method)(Q_(1,'kg'),**kwargs)
    processing=ProcessingSpecification('grain',{'meal':D('.5')})
    assert replace(bare,processing=processing).all_product_masses(Q_(D(2),'kg'))['meal'].magnitude==1


def test_generated_api_metadata_classifies_processing_and_preserves_uncertainty():
    from commodex.core.units.assays.industrial.polymers import PolymerAssay, create_polymer_context
    polymer=PolymerAssay(name='polymer',polymer='PE',density=Q_(D(900),'kg/m^3'))
    with pytest.raises(TypeError): create_polymer_context(object())
    result=convert_specification(Q_(D(2),'kg'),'g',assay=polymer,mode='pellet_mass',process_yield_fraction=D('.5'),return_metadata=True,uncertainties={'quantity':D('.1')})
    assert result.quantity.magnitude==1000
    assert result.classification==ConversionClassification.YIELD_DEPENDENT
    direct=convert_specification(Q_(D(2),'m^3'),'kg',assay=polymer,mode='volume_to_mass',return_metadata=True)
    assert direct.classification==ConversionClassification.ASSAY_DEPENDENT
    assert convert_specification(Q_(D(2),'kg'),'g',assay=polymer,strict=True,uncertainties={'quantity':D('.1')},covariance={},correlations={}).magnitude==2000
    class ScalarOutput:
        def mass_to_volume(self,quantity): return 1
    with pytest.raises(TypeError): convert_specification(Q_(1,'kg'),'m^3',assay=ScalarOutput(),mode='mass_to_volume')
