"""Independent blend moisture, energy loss and generation balance checks."""
from dataclasses import replace
from decimal import Decimal as D

import pytest

from commodex.core.units import processing as p, heat_content as h
from commodex.core.units.registry import Q_
from commodex.core.units.reference_conditions import GasReferenceConditions


def fuel(**changes):
    args = dict(gcv=Q_(D(20), 'MJ/kg'), ncv=Q_(D(18), 'MJ/kg'), basis='DB',
                thermodynamic_basis=h.ThermodynamicBasis.CONSTANT_PRESSURE,
                combustion_temperature=Q_(D('298.15'), 'K'))
    args.update(changes)
    return h.HeatContentAssay(**args)


def test_storage_no_holding_loss_and_quantity_efficiency():
    storage = p.EnergyStorageSpecification(name='test', charge_efficiency=D('.8'), discharge_efficiency=D('.9'))
    assert storage.output_energy(Q_(D(10), 'MWh')).magnitude == D('7.2')
    assert p._energy_systems_fraction(Q_(D('.4'), 'dimensionless'), 'eta') == D('.4')
    assert p.convert_thermal_efficiency(Q_(D('.9'), ''), assay=fuel(), source_basis='hhv', target_basis='lhv') == 1
    for basis in ('gar', 'nar'):
        with pytest.raises(ValueError, match='HHV/LHV'):
            p.convert_thermal_efficiency(.5, assay=fuel(), source_basis=basis, target_basis='lhv')
    for eta in (0, D('1.01')):
        with pytest.raises(ValueError):
            p.convert_thermal_efficiency(eta, assay=fuel(), source_basis='hhv', target_basis='lhv')
    assert p.gross_generation(Q_(D(9), 'MWh_e'), parasitic_load=Q_(D(1), 'MWh_e')).magnitude == 10
    chp = p.CHPSpecification(D('.3'), D('.4'), 'lhv').outputs(Q_(D(10), 'MWh_th'), fuel_basis='lhv')
    assert chp.gross_electrical_efficiency == D('.3')
    assert chp.net_electrical_efficiency == D('.3')


@pytest.mark.parametrize('assays,weights,weighting', [([], [], 'mass'), ([fuel()], [], 'mass'),
    ([fuel()], [1], 'volume'), ([fuel()], [Q_(0, 'kg')], 'mass'),
    ([fuel(), fuel()], [Q_(1, 'kg'), .5], 'mass')])
def test_fuel_blend_requires_compatible_positive_weight_contract(assays, weights, weighting):
    with pytest.raises(ValueError):
        p.blend_heat_content(assays, weights, weighting=weighting)


@pytest.mark.parametrize('changes,message', [
    ({'thermodynamic_basis': h.ThermodynamicBasis.UNSPECIFIED}, 'explicit thermodynamic'),
    ({'basis': 'DAF', 'ash_db_pct': D(10)}, 'whole-fuel'),
    ({'energy_role': 'recovered_hydrogen'}, 'combustion values'),
])
def test_blend_rejects_missing_or_excluded_energy_scope(changes, message):
    with pytest.raises(ValueError, match=message):
        p.blend_heat_content([fuel(**changes)], [1], weighting='mass')


def test_blend_does_not_invent_a_missing_calorific_counterpart():
    with pytest.raises(ValueError, match='no common'):
        p.blend_heat_content([fuel(ncv=None), fuel(gcv=None)], [.5, .5], weighting='mass')
    unknown_moisture = p.blend_heat_content([fuel(basis='AD')], [1], weighting='mass')
    assert unknown_moisture.moisture_pct is None
    molar = p.blend_heat_content([fuel(gcv=Q_(D(100), 'kJ/mol'), ncv=None)], [1], weighting='molar')
    assert molar.gcv.to('kJ/mol').magnitude == 100
    with pytest.raises(ValueError, match='molar mass'):
        p.blend_heat_content([fuel(gcv=Q_(D(100), 'kJ/mol'), ncv=None, basis='AD')], [1], weighting='molar')


@pytest.mark.parametrize('basis,condition', [('AS_FIRED', 'as_fired_state'),
    ('AS_DELIVERED', 'as_delivered_state'), ('REFERENCE_MOISTURE', 'reference_moisture_state')])
def test_named_condition_blend_reconstructs_mass_weighted_water_and_dry_ash(basis, condition):
    first = fuel(basis=basis, ash_db_pct=D(10), mineral_matter_db_pct=D(12),
                 **{condition: h.FuelCondition(D(10))})
    second = fuel(basis=basis, ash_db_pct=D(20), mineral_matter_db_pct=D(24),
                  **{condition: h.FuelCondition(D(30))})
    blend = p.blend_heat_content([first, second], [D('.5'), D('.5')], weighting='mass')
    assert getattr(blend, condition).moisture_pct == 20
    assert blend.ash_db_pct == D('14.375')
    assert blend.mineral_matter_db_pct == D('17.25')


def gas_state(water=0):
    return h.GasMoistureState(GasReferenceConditions(temperature=Q_(300, 'K'), absolute_pressure=Q_(100000, 'Pa'),
        compressibility_factor=D(1), water_mole_fraction=D(water)), dry_gas_molar_mass=Q_(D('.02'), 'kg/mol'))


def test_mass_weighted_gas_blend_uses_molar_water_weights():
    spec = fuel(basis='DRY_GAS', dry_gas_state=gas_state(), molar_mass=Q_(D('.02'), 'kg/mol'))
    blend = p.blend_heat_content([spec, spec], [D('.5'), D('.5')], weighting='mass', gas_state=gas_state())
    assert blend.gcv.magnitude == 20
    with pytest.raises(ValueError, match='water fraction'):
        p.blend_heat_content([spec], [1], weighting='molar', gas_state=gas_state('.01'))


def test_generation_supports_explicit_source_role_and_same_role_rescaling():
    process = p.GenerationProcess(efficiency=D('.4'))
    assert process.convert(Q_(D(10), 'MWh_th'), 'MWh').magnitude == 4
    assert process.convert(Q_(D(10), 'MWh_th'), 'kWh_th').magnitude == 10000
