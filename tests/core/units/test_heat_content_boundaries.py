"""Explicit calorific metadata, applicability domains and reaction identities."""
import commodex.core.units.heat_content as _domain_heat_content
import commodex.core.units.composition as _domain_composition
from dataclasses import replace
from decimal import Decimal as D
import sys
import pytest
import commodex.core.units as u
from commodex.core.units import heat_content as h


def ultimate():
    return _domain_heat_content.UltimateAnalysis(70,5,5,1,1,8,10)


def correlation():
    return _domain_heat_content.EmpiricalHeatCorrelation('declared linear test','analytical fixture',{'carbon_pct':D(40)},'AR',
        u.Q_(298.15,'K'),_domain_heat_content.ThermodynamicBasis.CONSTANT_PRESSURE,{'carbon_pct':(D(0),D(100))})


def laboratory():
    return _domain_heat_content.LaboratoryCalorificResult('lab-standard','report-1','test lab','AR','constant_pressure',
                                      u.Q_(298.15,'K'),u.Q_(20,'MJ/kg'),u.Q_(18,'MJ/kg'))


def heat():
    return _domain_heat_content.HeatContentAssay(gcv=u.Q_(D(20),'MJ/kg'),ncv=u.Q_(D(18),'MJ/kg'))


@pytest.mark.parametrize('value,error', [(True,TypeError),('1',TypeError),(D('NaN'),ValueError),(float('inf'),ValueError)])
def test_calorific_scalar_validation(value,error):
    with pytest.raises(error): h._calorific_models_dec(value,'sample')
    with pytest.raises(error): _domain_heat_content._number(value,'sample')


def test_calorific_quantity_text_and_basis_validation():
    with pytest.raises(ValueError): h._calorific_models_text('','source')
    with pytest.raises(TypeError): h._calorific_models_q(1,'kg','sample')
    with pytest.raises(ValueError): h._calorific_models_q(u.Q_(-1,'kg'),'kg','sample',nonnegative=True)
    with pytest.raises(ValueError): h._calorific_models_temp(u.Q_(0,'K'))
    with pytest.raises(TypeError): _domain_heat_content._basis(1)
    with pytest.raises(ValueError): h._calorific_models_analysis_basis('WET_GAS')
    with pytest.raises(ValueError): _domain_heat_content._report_basis('GAR','DB')
    with pytest.raises(TypeError): _domain_heat_content._quantity(1,'calorific value')


@pytest.mark.parametrize('changes', [{'carbon_pct':101},{'carbon_pct':69},{'basis':'DB'},
    {'basis':'DAF','carbon_pct':80,'moisture_pct':0},
    {'carbon_pct':0,'hydrogen_fuel_bound_pct':0,'oxygen_pct':0,'nitrogen_pct':0,'sulphur_pct':0,'ash_pct':0,'moisture_pct':100}])
def test_fuel_analysis_requires_a_complete_consistent_basis(changes):
    with pytest.raises(ValueError): replace(ultimate(),**changes)


def test_ultimate_and_proximate_independent_total_mass_and_hydrogen():
    analysis = ultimate()
    assert analysis.moisture_bound_hydrogen_pct == D(10)/D('8.936')
    assert analysis.total_hydrogen_pct == 5+D(10)/D('8.936')
    assert _domain_heat_content.ProximateAnalysis(10,8,30,52).fixed_carbon_pct == 52
    assert correlation().evaluate(analysis).magnitude == 28


@pytest.mark.parametrize('changes', [
    {'name':''},{'source':''},{'thermodynamic_basis':'unspecified'}, {'coefficients':{}},
    {'coefficients':{'invented':1}}, {'valid_ranges_pct':{'invented':(0,100)}},
    {'valid_ranges_pct':{}}, {'valid_ranges_pct':{'carbon_pct':(50,40)}},
])
def test_empirical_correlation_requires_declared_metadata_and_domains(changes):
    with pytest.raises(ValueError): replace(correlation(),**changes)


def test_correlation_applicability_and_nonpositive_output():
    with pytest.raises(ValueError): correlation().evaluate(None)
    with pytest.raises(ValueError): replace(correlation(),basis='DB').evaluate(ultimate())
    with pytest.raises(ValueError): replace(correlation(),valid_ranges_pct={'carbon_pct':(D(80),D(100))}).evaluate(ultimate())
    with pytest.raises(ValueError): replace(correlation(),intercept_mj_per_kg=-30).evaluate(ultimate())


@pytest.mark.parametrize('changes', [{'standard':''},{'thermodynamic_basis':'unspecified'},
    {'gcv':None,'ncv':None},{'gcv':u.Q_(0,'MJ/kg')},{'ncv':u.Q_(21,'MJ/kg')}])
def test_laboratory_results_cannot_claim_missing_or_inconsistent_measurements(changes):
    with pytest.raises(ValueError): replace(laboratory(),**changes)


@pytest.mark.parametrize('components', [{},{'unknown':(1,1)},{'CH4':(1,2)},{'H2O':(1,1)}])
def test_iso6976_component_table_requires_canonical_consistent_values(components):
    with pytest.raises(ValueError): _domain_heat_content.ISO6976Table('test edition','test table',u.Q_(298,'K'),components)


def test_component_summation_matches_independent_molar_energy():
    table = _domain_heat_content.ISO6976Table('test edition','test table',u.Q_(298,'K'),{'CH4':(D(900),D(800)), 'N2':(D(0),D(0))})
    gas = _domain_composition.GasComposition({'CH4':D('.9'),'N2':D('.1')})
    result = table.calculate(gas)
    assert result.hhv.to('MJ/kg').magnitude == 810/gas.molar_mass.magnitude
    assert result.lhv.to('MJ/kg').magnitude == 720/gas.molar_mass.magnitude
    with pytest.raises(TypeError): table.calculate({'CH4':1})
    with pytest.raises(ValueError): table.calculate(_domain_composition.GasComposition({'CO2':1}))


def test_optional_water_latent_heat_domain_and_missing_backend(monkeypatch):
    with pytest.raises(ValueError): _domain_heat_content.water_latent_heat(u.Q_(300,'K'),method='unknown')
    for temperature in (273.,647.096):
        with pytest.raises(ValueError): _domain_heat_content.water_latent_heat(u.Q_(temperature,'K'),method='iapws95')
    monkeypatch.setitem(sys.modules,'CoolProp.CoolProp',None)
    with pytest.raises(ImportError): _domain_heat_content.water_latent_heat(u.Q_(300,'K'),method='iapws95')


def test_reaction_pv_identity_in_both_directions():
    correction = _domain_heat_content.ideal_gas_combustion_correction(u.Q_(D(-2),'mol/kg'),u.Q_(D(300),'K'))
    assert correction.to('J/kg').magnitude == -2*D('8.314462618')*300
    qv = u.Q_(D(27),'MJ/kg')
    qp = _domain_heat_content.convert_combustion_heat(qv,source='constant_volume',target='constant_pressure',pressure_volume_correction=u.Q_(D(2),'MJ/kg'))
    assert qp.magnitude == 25
    assert _domain_heat_content.convert_combustion_heat(qp,source='constant_pressure',target='constant_volume',pressure_volume_correction=u.Q_(D(2),'MJ/kg')).magnitude == 27
    with pytest.raises(TypeError): _domain_heat_content.ideal_gas_combustion_correction(1,u.Q_(300,'K'))
    with pytest.raises(ValueError): _domain_heat_content.ideal_gas_combustion_correction(u.Q_(1,'mol'),u.Q_(300,'K'))
    for source,target,quantity in [('unspecified','constant_pressure',qv),('constant_pressure','constant_pressure',qv),
                                  ('constant_volume','constant_pressure',u.Q_(0,'MJ/kg'))]:
        with pytest.raises(ValueError): _domain_heat_content.convert_combustion_heat(quantity,source=source,target=target,pressure_volume_correction=u.Q_(1,'MJ/kg'))
    with pytest.raises(TypeError): _domain_heat_content.convert_combustion_heat(1,source='constant_volume',target='constant_pressure',pressure_volume_correction=u.Q_(1,'MJ/kg'))
    with pytest.raises(ValueError): _domain_heat_content.convert_combustion_heat(qv,source='constant_volume',target='constant_pressure',pressure_volume_correction=u.Q_(30,'MJ/kg'))


@pytest.mark.parametrize('changes', [
    {'moisture_correction_method':'measured'},{'method_source':''},{'laboratory_standard':''},{'laboratory_report_id':''},
    {'method':'component_sum'}, {'method':'standard_laboratory','method_source':'report'}, {'method':'explicit_ratio'},
    {'latent_heat_method':'unknown'},{'latent_heat_method':'iapws95'}, {'derivations':['step']}, {'derivations':('',)},
    {'ultimate_analysis':1}, {'proximate_analysis':1}, {'gcv':None,'ncv':None},
    {'as_fired_state':1},{'as_delivered_state':1},{'reference_moisture_state':1}, {'dry_gas_state':1},{'wet_gas_state':1},
    {'mineral_matter_gcv_correction':1}, {'mineral_matter_gcv_correction':u.Q_(D('NaN'),'MJ/kg')},
    {'basis':'AS_FIRED'}, {'hydrogen_pct':101}, {'ncv_to_gcv_ratio':D('1.1')},
    {'basis':'DB','moisture_pct':1}, {'moisture_pct':10,'as_received_moisture_pct':11},
    {'density':u.Q_(1,'kg')},{'density':u.Q_(1,'kg/m^3'),'standard_density':u.Q_(2,'kg/m^3')},
    {'reference_pressure':u.Q_(1,'barg')},
])
def test_heat_content_assay_rejects_inconsistent_metadata(changes):
    with pytest.raises((TypeError,ValueError)): replace(heat(),**changes)


def test_heat_content_analysis_must_match_moisture_ash_and_fuel_hydrogen():
    for changes in ({'moisture_pct':11},{'ash_db_pct':1},{'hydrogen_pct':1}):
        with pytest.raises(ValueError): replace(heat(),ultimate_analysis=ultimate(),**changes)
    analysis = replace(ultimate(),moisture_pct=0,carbon_pct=80,basis='DB')
    with pytest.raises(ValueError): replace(heat(),ultimate_analysis=analysis)
    with pytest.raises(ValueError): _domain_heat_content.FuelCondition(10,label='')
    with pytest.raises(TypeError): _domain_heat_content.GasMoistureState(None)
    reference = u.GasReferenceConditions.from_standard('iso15')
    with pytest.raises(ValueError): _domain_heat_content.GasMoistureState(replace(reference,water_mole_fraction=None))
    with pytest.raises(ValueError): _domain_heat_content.GasMoistureState(reference,source='')
    with pytest.raises(TypeError): _domain_heat_content.GasMoistureState.from_composition({},reference)
    with pytest.raises(ValueError): _domain_heat_content.GasMoistureState.from_composition(_domain_composition.GasComposition({'CH4':1}),replace(reference,water_mole_fraction=D('.1')))
