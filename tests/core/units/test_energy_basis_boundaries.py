"""Equivalent gallons and measured gas energy keep their explicit calorific basis."""
import commodex.core.units.heat_content as _domain_heat_content
from dataclasses import replace
from decimal import Decimal as D
import pint
import pytest
import commodex.core.units as u
from commodex.core.units import heat_content as h


def specification():
    return h.EnergySpec('synthetic equivalent',100000.,'HHV','independent arithmetic fixture')


@pytest.mark.parametrize('changes,error', [({'name':''},ValueError),({'source':''},ValueError),
    ({'energy_per_gallon_btu':0},ValueError),({'basis':1},TypeError),({'basis':'unknown'},ValueError),
    ({'fuel_type':'unknown'},ValueError)])
def test_equivalent_gallon_specs_require_complete_positive_metadata(changes,error):
    with pytest.raises(error): replace(specification(),**changes)


def test_equivalent_gallon_properties_and_scalar_inverse_share_exact_it_btu():
    spec = specification()
    assert spec.energy_per_gallon_joule == pytest.approx(105505585.262)
    assert spec.energy_per_gallon_mj == pytest.approx(105.505585262)
    assert spec.energy_per_gallon_kwh == pytest.approx(105.505585262/3.6)
    assert spec.as_quantity().magnitude == 100000
    equivalent = h.energy_to_gge(u.Q_(D(200000),'Btu_it'),spec,basis='HHV')
    assert equivalent.value == 2
    assert h.gge_to_energy(equivalent,spec).magnitude == 200000
    assert h.gge_to_energy(D(2),spec,target_unit='MJ',target_basis='HHV').magnitude == pytest.approx(D('211.011170524'))
    assert h.resolve_energy_spec(spec) is spec
    dge = replace(spec,fuel_type='DGE')
    assert h.dge_to_energy(2,dge).magnitude == 200000
    assert h.energy_to_dge(u.Q_(200000,'Btu_it'),dge,basis='HHV').value == 2
    key = next(iter(h.DGE_SPECS))
    assert h.resolve_energy_spec(key+'_DGE',fuel_type='DGE') == h.DGE_SPECS[key]
    with pytest.raises(ValueError): h.resolve_energy_spec(spec,fuel_type='invalid')
    with pytest.raises(TypeError): h.resolve_energy_spec(None)
    with pytest.raises(ValueError): h.resolve_energy_spec('unknown')
    with pytest.raises(ValueError): h.gge_to_energy(1)
    with pytest.raises(ValueError): h.gge_to_energy(-1,spec)
    with pytest.raises(ValueError): h.gge_to_energy(replace(equivalent,fuel_type='DGE'),spec)
    with pytest.raises(ValueError): h.gge_to_energy(equivalent,replace(spec,energy_per_gallon_btu=110000))
    with pytest.raises(pint.DimensionalityError): h.gge_to_energy(equivalent,target_unit='kg')
    with pytest.raises(pint.DimensionalityError): h.energy_to_gge(u.Q_(1,'kg'),spec,basis='HHV')
    with pytest.raises(TypeError): h.energy_to_gge(1,spec,basis='HHV')
    with pytest.raises(ValueError): h.energy_to_gge(u.Q_(-1,'MJ'),spec,basis='HHV')
    with pytest.raises(ValueError): replace(equivalent,value=-1)
    with pytest.raises(ValueError): replace(equivalent,fuel_type='unknown')
    with pytest.raises(ValueError): h.energy_to_gge(u.Q_(1,'MWh_hhv'),spec,basis='LHV')
    with pytest.raises(ValueError): h.gge_to_energy(equivalent,target_unit='MWh_hhv',target_basis='LHV',basis_conversion_ratio=D('.9'))


@pytest.mark.parametrize('source,target,ratio,error', [('HHV','HHV',D('.9'),ValueError),('HHV','LHV',0,ValueError),
    ('HHV','LHV',D('1.1'),ValueError),('LHV','HHV',D('.9'),ValueError),('LHV','HHV',None,ValueError)])
def test_basis_ratios_cannot_invert_physical_hhv_lhv_ordering(source,target,ratio,error):
    with pytest.raises(error): h._converters_energy_resolve_basis_multiplier(source,target,ratio)


def test_identity_basis_ratio_and_bad_reference_schema(tmp_path):
    assert h._converters_energy_resolve_basis_multiplier('HHV','HHV',1) == 1
    assert h._converters_energy_resolve_basis_multiplier('LHV','HHV',D('1.1')) == D('1.1')
    source = tmp_path/'energy.json'
    source.write_text('{"schema_version":99}',encoding='utf-8')
    with pytest.raises(ValueError): h._converters_energy_load_energy_specs(source)
    with pytest.raises(ValueError): _domain_heat_content._kind('unknown')


@pytest.mark.parametrize('number',[2.,D(2)])
def test_measured_gas_scalar_and_quantity_accounting(number):
    result = h.gas_volume_to_energy(number,D(40) if isinstance(number,D) else 40.,reference_conditions='iso15')
    assert result.energy.to('MJ').magnitude == 80 and result.reference_conditions == 'iso15'
    assert isinstance(result.energy.magnitude,type(number))
    custom = u.GasReferenceConditions(u.Q_(300,'K'),u.Q_(100,'kPa'),standard_id='custom-meter')
    assert h.gas_volume_to_energy(number,40.,reference_conditions=custom,target_unit='GJ').reference_conditions == 'custom-meter'
    geometric = h.gas_volume_to_energy(u.Q_(number,'m^3'),u.Q_(40.,'MJ/m^3'),reference_conditions=replace(custom,standard_id=None),target_unit='GJ')
    assert float(geometric.energy.magnitude) == pytest.approx(.08)
    assert '300' in geometric.reference_conditions
    volume = h.energy_to_gas_volume(u.Q_(number,'MJ'),u.Q_(D(40),'MJ/m^3'),reference_conditions='iso15',target_unit='liter')
    assert float(volume.magnitude) == pytest.approx(50.)


def test_measured_gas_energy_rejects_mixed_types_bad_units_and_negative_values():
    cv = u.Q_(40,'MJ/m^3')
    with pytest.raises(TypeError): h.gas_volume_to_energy(u.Q_(1,'m^3'),40,reference_conditions='iso15')
    with pytest.raises(ValueError): h.gas_volume_to_energy(1,40)
    for volume,calorific in [(-1,40),(1,0)]:
        with pytest.raises(ValueError): h.gas_volume_to_energy(volume,calorific,reference_conditions='iso15')
        with pytest.raises(ValueError): h.gas_volume_to_energy(u.Q_(volume,'m^3'),u.Q_(calorific,'MJ/m^3'),reference_conditions='iso15')
    with pytest.raises(pint.DimensionalityError): h.gas_volume_to_energy(u.Q_(1,'m^3'),cv,reference_conditions='iso15',target_unit='kg')
    with pytest.raises(ValueError): h.gas_volume_to_energy(1,40,reference_conditions='')
    with pytest.raises(pint.DimensionalityError): h.gas_volume_to_energy(u.Q_(1,'kg'),u.Q_(40,'MJ/kg'),reference_conditions='iso15')
    with pytest.raises(TypeError): h.energy_to_gas_volume(1,cv,reference_conditions='iso15')
    with pytest.raises(pint.DimensionalityError): h.energy_to_gas_volume(u.Q_(1,'kg'),cv,reference_conditions='iso15')
    with pytest.raises(ValueError): h.energy_to_gas_volume(u.Q_(-1,'MJ'),cv,reference_conditions='iso15')
    with pytest.raises(ValueError): h.energy_to_gas_volume(u.Q_(1,'MJ'),u.Q_(0,'MJ/m^3'),reference_conditions='iso15')
    with pytest.raises(pint.DimensionalityError): h.energy_to_gas_volume(u.Q_(1,'MJ'),cv,reference_conditions='iso15',target_unit='kg')
    with pytest.raises(TypeError): h.GasEnergyResult(1,'HHV','iso15')
    with pytest.raises(pint.DimensionalityError): h.GasEnergyResult(u.Q_(1,'kg'),'HHV','iso15')
    with pytest.raises(ValueError): h.GasEnergyResult(u.Q_(1,'MJ'),'HHV','')


@pytest.mark.parametrize('composition,options,error', [({}, {},ValueError),({'CH4':1},{'real_gas':1},TypeError),
    ({'CH4':1},{'standard':'unknown'},ValueError),({'unknown':1},{},ValueError),({'CH4':-1},{},ValueError),
    ({'CH4':1},{'normalize_composition':1},TypeError),({'H2O':1},{},ValueError),
    ({'CH4':1},{'reference_conditions':'unknown'},ValueError),
    ({'CH4':1},{'reference_conditions':'din0','real_gas':True},ValueError),
    ({'N2':1},{'standard':'GPA_2172'},ValueError),
    ({'CH4':1},{'standard':'GPA_2172','reference_conditions':'unknown'},ValueError)])
def test_composition_calorific_inputs_must_match_the_supported_reference_model(composition,options,error):
    with pytest.raises(error): h.calculate_gas_calorific_value(composition,**options)


def test_composition_calorific_values_follow_explicit_ideal_state_scaling():
    reference = u.GasReferenceConditions(u.Q_(300,'K'),u.Q_(100,'kPa'),compressibility_factor=D(1),water_mole_fraction=D(0))
    value = h.calculate_gas_calorific_value({'CH4':1},reference_conditions=reference,real_gas=False)
    twice = h.calculate_gas_calorific_value({'CH4':1},reference_conditions=replace(reference,absolute_pressure=u.Q_(200,'kPa')),real_gas=False)
    assert twice.to(value.units).magnitude == value.magnitude*2
    for changes in ({'water_mole_fraction':D('.01')},{'combustion_reference_temperature':u.Q_(300,'K')},{'compressibility_factor':D('.9')}):
        with pytest.raises(ValueError): h.calculate_gas_calorific_value({'CH4':1},reference_conditions=replace(reference,**changes),real_gas=False)
    with pytest.raises(ValueError): h.gas_volume_to_energy(u.Q_(1,'Nm3'),u.Q_(40,'MJ/Nm3'),reference_conditions='iso15')


def test_heat_content_metadata_route_and_invalid_extension_adapter():
    spec = _domain_heat_content.HeatContentAssay(gcv=u.Q_(20,'MJ/kg'),ncv=u.Q_(18,'MJ/kg'))
    result = _domain_heat_content.convert_heat_content(u.Q_(D(2),'kg'),'MJ',assay=spec,return_metadata=True)
    assert result.quantity.magnitude == 36 and result.method == 'convert_heat_content'
    with pytest.raises(TypeError): _domain_heat_content.convert_heat_content(1,'MJ',assay=spec)
    with pytest.raises(ValueError): _domain_heat_content.convert_heat_content(u.Q_(D('NaN'),'kg'),'MJ',assay=spec)
    class InvalidAdapter:
        def as_heat_content(self): return 1
    with pytest.raises(TypeError): _domain_heat_content.heat_content_from_assay(InvalidAdapter())
