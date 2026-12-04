"""Fuel energy, carrier recovery, liquid shrinkage and credit accounting."""
from dataclasses import replace
from decimal import Decimal as D
import math
import pint
import pytest
import commodex.core.units as u


def clean():
    return u.CleanFuelAssay('carrier', 20., 24., 2., 800., .2, 4.)


def bio():
    return u.BiofuelAssay('biofuel', 800., 20., 24., 1.5, 'D4', 40., .001, 2.)


def ngl():
    return u.NGLAssay('LPG', .5, 100000., 90000., 30., 40., 100., .001, 600.)


@pytest.mark.parametrize('factory,forward,inverse,source,target,factor', [
    (clean, 'mass_to_energy', 'energy_to_mass', 'kg', 'MJ', 20.),
    (clean, 'gas_volume_to_mass', 'mass_to_gas_volume', 'Nm3_0C_101325kPa_dry', 'kg', 2.),
    (clean, 'liquid_volume_to_mass', 'mass_to_liquid_volume', 'm^3', 'kg', 800.),
    (clean, 'liquid_volume_to_energy', 'energy_to_liquid_volume', 'm^3', 'MJ', 16000.),
    (bio, 'volume_to_mass', 'mass_to_volume', 'm^3', 'kg', 800.),
    (bio, 'mass_to_energy', 'energy_to_mass', 'kg', 'MJ', 20.),
    (bio, 'volume_to_energy', 'energy_to_volume', 'm^3', 'MJ', 16000.),
    (ngl, 'volume_to_energy', 'energy_to_volume', 'gallon', 'Btu_it', 100000.),
    (ngl, 'liquid_to_gas_shrinkage', 'gas_shrinkage_to_liquid', 'gallon', 'scf_60F_14696psi_dry', 30.),
    (ngl, 'refrigerated_volume_to_mass', 'mass_to_refrigerated_volume', 'm^3', 'kg', 600.),
])
@pytest.mark.parametrize('number', [2.5, D('2.5')])
def test_independent_physical_factors_and_inverse(factory, forward, inverse, source, target, factor, number):
    assay = factory()
    output = getattr(assay, forward)(u.Q_(number, source))
    assert float(output.to(target).magnitude) == pytest.approx(float(number)*factor)
    restored = getattr(assay, inverse)(output).to(source)
    assert isinstance(restored.magnitude, type(number))
    assert float(restored.magnitude) == pytest.approx(float(number))
    with pytest.raises(TypeError): getattr(assay, forward)(1)
    with pytest.raises(TypeError): getattr(assay, inverse)(1)


@pytest.mark.parametrize('factory', [clean, bio, ngl])
@pytest.mark.parametrize('basis', ['hhv', 'gcv', 'lhv', 'ncv'])
def test_heating_value_basis_synonyms_and_context_edges(factory, basis):
    assay = factory()
    assert assay.as_context(basis=basis).name
    mass = u.Q_(D(2), 'mt')
    energy = assay.mass_to_energy(mass, basis=basis)
    assert float(assay.energy_to_mass(energy, basis=basis).to('mt').magnitude) == pytest.approx(2)
    if factory is ngl:
        assert float(energy.to('MMBtu_it').magnitude) == pytest.approx(2*assay.gal_per_mt*(100000 if basis in ('hhv','gcv') else 90000)/1e6)
    else:
        assert float(energy.to('MJ').magnitude) == pytest.approx(4000*(12 if basis in ('hhv','gcv') else 10))
    with pytest.raises(ValueError): assay.mass_to_energy(mass, basis='unknown')


def test_clean_fuel_energy_densities_and_carrier_recovery():
    model = clean()
    for property_name, expected in {
        'lhv_kwh_per_kg': 20/3.6, 'hhv_kwh_per_kg': 24/3.6,
        'lhv_mwh_per_mt': 20/3.6, 'hhv_mwh_per_mt': 24/3.6,
        'lhv_mmbtu_per_mt': 20/1.05505585262, 'hhv_mmbtu_per_mt': 24/1.05505585262,
        'lhv_mj_per_nm3': 40, 'hhv_mj_per_nm3': 48, 'lhv_gj_per_m3_liquid': 16,
        'carbon_intensity_g_co2e_per_mj_lhv': 200,
    }.items():
        assert getattr(model, property_name) == pytest.approx(expected)
    for name, inverse in [('contained_hydrogen_mass', 'carrier_mass_for_hydrogen')]:
        result = getattr(model, name)(u.Q_(D(100), 'kg'), cracking_efficiency=.75)
        assert float(result.magnitude) == pytest.approx(15)
        assert float(getattr(model, inverse)(result, cracking_efficiency=.75).magnitude) == pytest.approx(100)
        for method in (name, inverse):
            with pytest.raises(TypeError): getattr(model, method)(1)
            with pytest.raises(ValueError): getattr(model, method)(u.Q_(1,'kg'), cracking_efficiency=0)
            with pytest.raises(pint.DimensionalityError): getattr(model, method)(u.Q_(1,'m'))
            with pytest.raises(ValueError): getattr(replace(model, hydrogen_mass_fraction=None), method)(u.Q_(1,'kg'))
    missing = replace(model, density_kg_per_nm3=None, liquid_density_kg_per_m3=None, carbon_intensity_kg_co2e_per_kg=None)
    for name in ('lhv_mj_per_nm3', 'hhv_mj_per_nm3', 'lhv_gj_per_m3_liquid', 'carbon_intensity_g_co2e_per_mj_lhv'):
        assert getattr(missing, name) is None
    for name, unit in [('gas_volume_to_mass','Nm3_0C_101325kPa_dry'), ('mass_to_gas_volume','kg'),
                       ('liquid_volume_to_mass','m^3'), ('mass_to_liquid_volume','kg')]:
        with pytest.raises(ValueError): getattr(missing, name)(u.Q_(1,unit))


def test_biofuel_properties_regulatory_credits_and_temperature():
    model = bio()
    for property_name, expected in {
        'specific_gravity': 800/999.102, 'bbl_per_mt': 1000/(800*.158987294928),
        'gal_per_mt': 1000/(800*.003785411784), 'lhv_mj_per_l': 16, 'hhv_mj_per_l': 19.2,
        'lhv_btu_per_gal': 16*3.785411784/.00105505585262,
        'lhv_mwh_per_mt': 20/3.6, 'hhv_mwh_per_mt': 24/3.6,
        'lhv_mmbtu_per_mt': 20/1.05505585262, 'hhv_mmbtu_per_mt': 24/1.05505585262,
    }.items(): assert getattr(model, property_name) == pytest.approx(expected)
    assert model.rins_generated(u.Q_(10,'gallon')) == 15
    assert model.ghg_savings_pct(100) == 60
    assert model.lcfs_credits_mt(u.Q_(1,'m^3'),100,eer=1.1) == pytest.approx(70*16000/1e6)
    assert model.red_compliance_energy(u.Q_(1,'m^3')).to('GJ').magnitude == 32
    for observed in (25., u.Q_(25,'degC')):
        assert model.volume_correction_factor(observed) == pytest.approx(math.exp(-.001*10*(1+.8*.001*10)))
    with pytest.raises(ValueError): model.volume_correction_factor(float('inf'))
    with pytest.raises(ValueError): replace(model, thermal_expansion_coeff_per_c=None).volume_correction_factor(20)
    with pytest.raises(TypeError): model.rins_generated(1)
    with pytest.raises(ValueError): replace(model, epa_rin_ev=None).rins_generated(u.Q_(1,'gallon'))
    with pytest.raises(ValueError): model.ghg_savings_pct(0)
    with pytest.raises(ValueError): replace(model, carbon_intensity_g_co2e_per_mj=None).ghg_savings_pct()
    with pytest.raises(ValueError): replace(model, carbon_intensity_g_co2e_per_mj=None).lcfs_credits_mt(u.Q_(1,'m^3'),100)
    with pytest.raises(ValueError): model.lcfs_credits_mt(u.Q_(1,'m^3'),-1)
    with pytest.raises(ValueError): model.lcfs_credits_mt(u.Q_(1,'m^3'),100,eer=0)


def test_biofuel_blending_conserves_mass_and_energy_weighted_credits():
    first, second = bio(), replace(bio(), density_kg_per_m3=1000., lhv_mj_per_kg=10., hhv_mj_per_kg=12., carbon_intensity_g_co2e_per_mj=60., rin_d_code='D6')
    blended = first.blend_with(second, self_volume_fraction=.25)
    mass, energy = .25*800+.75*1000, .25*800*20+.75*1000*10
    assert blended.density_kg_per_m3 == mass
    assert blended.lhv_mj_per_kg == pytest.approx(energy/mass)
    assert blended.carbon_intensity_g_co2e_per_mj == pytest.approx((.25*800*20*40+.75*1000*10*60)/energy)
    assert blended.epa_rin_ev == 1.5 and blended.rin_d_code is None
    missing = replace(second, epa_rin_ev=None, carbon_intensity_g_co2e_per_mj=None, thermal_expansion_coeff_per_c=None)
    blend = first.blend_with(missing, self_volume_fraction=.5)
    assert blend.epa_rin_ev is blend.carbon_intensity_g_co2e_per_mj is blend.thermal_expansion_coeff_per_c is None


def test_lpg_properties_and_mole_weighted_vapour_pressure():
    model = ngl()
    gallon_mass = float(model.volume_to_mass(u.Q_(1,'gallon')).to('kg').magnitude)
    for prop, expected in {'bbl_per_mt': model.gal_per_mt/42, 'hhv_mmbtu_per_bbl': 4.2,
                          'lhv_mmbtu_per_bbl': 3.78, 'hhv_mmbtu_per_mt': model.gal_per_mt*.1,
                          'lhv_mmbtu_per_mt': model.gal_per_mt*.09,
                          'hhv_mj_per_kg': 100000*.00105505585262/gallon_mass,
                          'lhv_mj_per_kg': 90000*.00105505585262/gallon_mass}.items():
        assert getattr(model, prop) == pytest.approx(expected)
    other = replace(model, specific_gravity_60f=.6, molecular_weight_g_per_mol=60., vapor_pressure_psia_100f=200.)
    blend = model.blend_with(other, self_volume_fraction=.5)
    n1, n2 = .5*.5/40, .5*.6/60
    assert blend.vapor_pressure_psia_100f == pytest.approx((100*n1+200*n2)/(n1+n2))
    fallback = model.blend_with(replace(other, molecular_weight_g_per_mol=None), self_volume_fraction=.5)
    assert fallback.molecular_weight_g_per_mol is None and fallback.vapor_pressure_psia_100f == 150
    missing = replace(other, molecular_weight_g_per_mol=None, vapor_pressure_psia_100f=None,
                      thermal_expansion_coeff_per_c=None, refrigerated_density_kg_per_m3=None)
    incomplete = model.blend_with(missing, self_volume_fraction=.5)
    assert incomplete.vapor_pressure_psia_100f is incomplete.thermal_expansion_coeff_per_c is incomplete.refrigerated_density_kg_per_m3 is None
    for observed in (25., u.Q_(25,'degC')):
        assert model.volume_correction_factor(observed,ref_temp_c=15) == pytest.approx(math.exp(-.01008))
    with pytest.raises(ValueError): model.volume_correction_factor(float('inf'))
    with pytest.raises(ValueError): missing.volume_correction_factor(20)
    for method, unit in [('refrigerated_volume_to_mass','m^3'),('mass_to_refrigerated_volume','mt')]:
        with pytest.raises(ValueError): getattr(missing, method)(u.Q_(1,unit))


@pytest.mark.parametrize('factory,changes', [
    (clean, {'lhv_mj_per_kg':0}), (clean, {'hhv_mj_per_kg':1}), (clean, {'density_kg_per_nm3':0}),
    (clean, {'liquid_density_kg_per_m3':0}), (clean, {'hydrogen_mass_fraction':0}), (clean, {'carbon_intensity_kg_co2e_per_kg':-1}),
    (bio, {'density_kg_per_m3':499}), (bio, {'lhv_mj_per_kg':0}), (bio, {'hhv_mj_per_kg':1}),
    (bio, {'epa_rin_ev':0}), (bio, {'thermal_expansion_coeff_per_c':0}), (bio, {'red_energy_multiplier':.5}),
    (ngl, {'specific_gravity_60f':.2}), (ngl, {'hhv_btu_per_gal':0}), (ngl, {'lhv_btu_per_gal':0}),
    (ngl, {'gas_equivalent_scf_per_gal':0}), (ngl, {'molecular_weight_g_per_mol':0}), (ngl, {'vapor_pressure_psia_100f':-1}),
    (ngl, {'thermal_expansion_coeff_per_c':0}), (ngl, {'refrigerated_density_kg_per_m3':0}),
])
def test_invalid_physical_assay_parameters(factory, changes):
    with pytest.raises(ValueError): replace(factory(), **changes)


@pytest.mark.parametrize('factory', [bio, ngl])
def test_blend_input_contracts(factory):
    model = factory()
    with pytest.raises(TypeError): model.blend_with(1,self_volume_fraction=.5)
    with pytest.raises(ValueError): model.blend_with(model,self_volume_fraction=-.1)
