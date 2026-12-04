"""Calorific metadata boundaries and independent analytical state projections."""
from dataclasses import replace
from decimal import Decimal as D
import pytest
from commodex.core.units import Q_
import commodex.core.units.heat_content as h
from commodex.core.units.assays.base import MaterialSpec
from commodex.core.units.composition import MaterialComposition, MaterialProperties, CompositionBasis
from commodex.core.units.exceptions import MissingAssayError, IncompatibleAnalyticalBasisError, MissingReferenceConditionsError
from commodex.core.units.reference_conditions import GasReferenceConditions
from tests.core.units.test_heat_content_bases import gas_spec


def solid(**updates):
    values=dict(gcv=Q_(D(30),'MJ/kg'),ncv=Q_(D(25),'MJ/kg'),moisture_pct=D(10))
    values.update(updates)
    return h.HeatContentAssay(**values)


def test_component_aliases_and_invalid_calorific_metadata_are_explicit_errors():
    class DuplicateRows(dict):
        def items(self):
            return [('CH4',(D(900),D(800))),('CH4',(D(900),D(800)))]
    with pytest.raises(ValueError): h.ISO6976Table('supplied edition','test component data',Q_(D(298),'K'),DuplicateRows())
    with pytest.raises(ValueError): solid(energy_role='other')
    with pytest.raises(MissingAssayError): solid(ncv=None,ncv_reference_temperature=Q_(D(298),'K'))
    with pytest.raises(ValueError): solid(standard_volume_factors=(('kg',D(1)),))
    with pytest.raises(ValueError): solid(standard_volume_factors=(('scf',D(1)),('scf',D(1))))
    with pytest.raises(MissingAssayError): h.HeatContentAssay(gcv=Q_(D(30),'MJ/m^3'),ncv=Q_(D(25),'MJ/mol'))
    with pytest.raises(MissingAssayError): h.HeatContentAssay(gcv=Q_(D(30),'MJ/second'))


def test_condition_and_gas_metadata_must_agree_with_the_measured_state():
    gas,_=gas_spec()
    with pytest.raises(ValueError): replace(gas,molar_mass=Q_(D(100),'g/mol'))
    with pytest.raises(ValueError): replace(gas,standard_density=Q_(D(100),'kg/Sm3'))
    with pytest.raises(ValueError): replace(gas,reference_temperature=Q_(D(500),'K'))
    molar=h.HeatContentAssay(gcv=Q_(D(1),'MJ/mol'),basis='DRY_GAS',dry_gas_state=h.GasMoistureState(GasReferenceConditions.from_standard('iso15')))
    assert replace(molar,standard_density=Q_(D(1),'kg/Sm3')).standard_density is not None
    with pytest.raises(MissingReferenceConditionsError): solid()._moisture('AS_FIRED')
    with pytest.raises(IncompatibleAnalyticalBasisError): solid()._moisture('DRY_GAS')
    assert solid()._mass_per_dry_kg('AR')==D(1)/D('.9')
    with pytest.raises(ValueError): gas._gas_molar_value(Q_(1,'MJ/s'),gas.dry_gas_state)
    with pytest.raises(ValueError): gas._gas_value_from_molar(Q_(1,'MJ/mol'),gas.dry_gas_state,'MJ/s')


def test_estimation_and_analytical_rebasing_require_mass_specific_data():
    volumetric=h.HeatContentAssay(gcv=Q_(D(30),'MJ/m^3'),method='latent_water',hydrogen_pct=D(5),moisture_pct=D(10))
    with pytest.raises(ValueError): volumetric.calorific_value('ncv')
    with pytest.raises(ValueError): volumetric.calorific_value('gcv',basis='DB')
    with pytest.raises(IncompatibleAnalyticalBasisError): solid(thermodynamic_basis='constant_volume')._require_moisture_correction()
    assert solid().for_basis('AR',density=Q_(D(900),'kg/m^3'),molar_mass=Q_(D(20),'g/mol')).density.magnitude==900
    dried=solid(basis='AD',moisture_pct=D(5),ncv=None).for_basis('DB')
    assert dried.air_dried_moisture_pct==5
    measured=solid(ncv=None,thermodynamic_basis='constant_volume')
    assert measured.calorific_method('gcv')==h.CalorificMethod.MEASURED
    with pytest.raises(MissingAssayError): measured.calorific_method('ncv')
    with pytest.raises(ValueError): measured.for_thermodynamic_basis('constant_pressure',gcv_pv_correction=Q_(1,'MJ/kg'),ncv_pv_correction=Q_(1,'MJ/kg'))
    assert measured.for_thermodynamic_basis('constant_pressure',gcv_pv_correction=Q_(1,'MJ/kg')).ncv is None
    with pytest.raises(TypeError): h.HeatContentAssay.from_laboratory(object())
    with pytest.raises(TypeError): h.HeatContentAssay.from_ultimate_analysis(object(),correlation=object())


@pytest.mark.parametrize('basis,moisture,expected',[(CompositionBasis.DRY,None,D(10)),(CompositionBasis.AS_RECEIVED,D('.2'),D('12.5')),(CompositionBasis.MOLAR,None,None),(CompositionBasis.AIR_DRIED,None,None)])
def test_composable_heat_adapters_retain_ash_and_molar_metadata(basis,moisture,expected):
    props=MaterialProperties(molar_mass=Q_(D(20),'g/mol'),moisture=moisture)
    comp=MaterialComposition({'C':D('.5')},basis=basis,moisture_fraction=moisture,ash_fraction=D('.1'))
    result=h.heat_content_from_assay(MaterialSpec('material',props,comp),gcv=Q_(D(30),'MJ/kg'))
    assert result.ash_db_pct==expected
    assert result.molar_mass.to('g/mol').magnitude==20
    assert h.heat_content_from_assay(props,gcv=Q_(D(30),'MJ/kg')).gcv.magnitude==30


def test_thermal_electrical_conversion_requires_energy_and_correct_heat_rate_role():
    with pytest.raises(ValueError): h.heat_rate_from_efficiency(D('.5'),unit='MWh_e/MWh_th')
    with pytest.raises(TypeError): h.thermal_to_output(1,efficiency=D('.5'))
    with pytest.raises(ValueError): h.thermal_to_output(Q_(1,'kg'),efficiency=D('.5'))


def test_gas_standard_factor_searches_preserve_unmapped_native_molar_basis():
    gas,_=gas_spec()
    for factors in [(('Nm3',D(1)),), (('Nm3',D(1)),('m^3',D(1))), (('m^3',D(1)),)]:
        configured=replace(gas,standard_volume_factors=factors)
        expected=gas.energy_density('MJ/mol').magnitude
        assert configured.energy_density('MJ/mol').magnitude==expected
    # A custom metering state need not match a named dry-volume preset.
    custom=replace(gas.dry_gas_state,reference=replace(gas.dry_gas_state.reference,temperature=Q_(D(299),'K')))
    independent=h.HeatContentAssay(gcv=Q_(D(1),'MJ/mol'),basis='DRY_GAS',dry_gas_state=custom,wet_gas_state=gas.wet_gas_state)
    assert independent.for_basis('WET_GAS',kind='gcv').for_basis('DRY_GAS',kind='gcv').standard_density is None


def test_basis_projection_uses_explicit_target_metadata_and_rejects_unrelated_units():
    from tests.core.units.test_heat_content_bases import solid_spec
    material=solid_spec()
    with pytest.raises(IncompatibleAnalyticalBasisError): material.energy_density('MJ/mol',kind='gcv',basis='AS_FIRED')
    gas,_=gas_spec()
    wet=gas.wet_gas_state
    projected=gas.for_basis('WET_GAS',density=wet.density,molar_mass=wet.molar_mass)
    assert projected.density==wet.density and projected.molar_mass==wet.molar_mass
    from commodex.core.units.assays.energy.biofuels import CleanFuelAssay
    clean=CleanFuelAssay('mass-only clean fuel',20.,25.)
    assert h.heat_content_from_assay(clean).density is None
