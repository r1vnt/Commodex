"""Explicit liquid method, calibration and blend validation contracts."""
from dataclasses import replace
from datetime import date
from decimal import Decimal as D
import pytest
import pint
from commodex.core.units.registry import ureg
from commodex.core.units.assays.energy import petroleum as p

Q = ureg.Quantity


@pytest.fixture
def liquid():
    state = p.LiquidState(Q(15, 'degC'), Q(101325, 'Pa'))
    spec = p.LiquidProductSpec('oil', 'crude', state, Q(800, 'kg/m^3'))
    bounds = p.LiquidApplicability((Q(0, 'degC'), Q(100, 'degC')),
                                 (Q(1000, 'Pa'), Q(5000000, 'Pa')),
                                 (Q(500, 'kg/m^3'), Q(1200, 'kg/m^3')))
    method = p.constant_coefficient_liquid_method(product='crude', thermal_expansion=Q(.001, '1/K'),
        compressibility=Q(1e-9, '1/Pa'), applicability=bounds, source='synthetic fixture')
    return state, spec, bounds, method


def test_crude_categories_parity_and_input_validation(liquid):
    state, spec, bounds, method = liquid
    for api, category in ((40, 'light'), (25, 'medium'), (15, 'heavy'), (5, 'extra_heavy')):
        assay = p.CrudeAssay(api_gravity=api)
        assert assay.gravity_class == category
        assert assay.is_sweet is None
        for in_air in (False, True):
            assert assay.mt_to_bbl(assay.bbl_to_mt(100, in_air=in_air), in_air=in_air) == pytest.approx(100)
    for sulfur in (.5, 1):
        assert p.CrudeAssay(api_gravity=30, sulfur_percentage=sulfur).is_sweet == (sulfur <= .5)
    for kwargs in ({}, {'api_gravity': 30, 'specific_gravity': .8}, {'product_group': 'bad', 'api_gravity': 30},
                   {'api_gravity': 30, 'sulfur_percentage': 101}, {'api_gravity': 30, 'tan': -1}):
        with pytest.raises(ValueError):
            p.CrudeAssay(**kwargs)
    assay = p.CrudeAssay(bbl_per_mt=7)
    assert assay.bbl_per_mt == 7
    with pytest.raises(ValueError):
        assay.as_liquid_spec(product='jet')
    with pytest.raises(TypeError):
        assay.correction_factors(state, method=None)
    for temperature in (True, -500):
        with pytest.raises((TypeError, ValueError)):
            assay.volume_correction_factor(temperature)
    for group in ('crude', 'gasoline', 'distillate'):
        assert p.CrudeAssay(api_gravity=30, product_group=group).volume_correction_factor(Q(60, 'degF')) == 1
    with pytest.raises(ValueError):
        assay.volume_correction_factor(1e8)
    for volume, temperature, kwargs in ((1, 60, {}), (Q(1, 'kg'), 60, {}), (Q(1, 'bbl'), 60, {'bsw_percentage': True}),
        (Q(1, 'bbl'), 60, {'bsw_percentage': 100}), (Q(1, 'bbl'), 60, {'method': method}), (Q(-1, 'bbl'), 60, {})):
        with pytest.raises((TypeError, ValueError, pint.DimensionalityError)):
            assay.correct_volume_to_60f(volume, temperature, **kwargs)
    assert assay.net_standard_volume(Q(100, 'bbl'), 60, 1).magnitude == pytest.approx(99)
    blank = p.CrudeAssay(api_gravity=30)
    assert blank.blend_with(blank, self_volume_fraction=.5).tan is None


def test_liquid_method_type_bounds_and_solver_endpoints(liquid):
    state, spec, bounds, method = liquid
    for constructor, kwargs in ((p.LiquidState, {'temperature': 15, 'absolute_pressure': Q(1, 'bar')}),
            (p.LiquidState, {'temperature': Q(15, 'degC'), 'absolute_pressure': 1}),
            (p.LiquidProductSpec, dict(name='oil', product='crude', reference=None, reference_density=Q(800, 'kg/m^3')))):
        with pytest.raises(TypeError):
            constructor(**kwargs)
    for kwargs in ({'temperature_range': (Q(1, 'K'),)}, {'density_range': (Q(1000, 'kg/m^3'), Q(500, 'kg/m^3'))},
                   {'ethanol_fraction_range': (D('.2'),)}, {'ethanol_fraction_range': (D('.8'), D('.2'))}):
        with pytest.raises(ValueError):
            replace(bounds, **kwargs)
    with pytest.raises(ValueError):
        p.LiquidCorrectionFactors(0, 1)
    for kwargs in ({'products': frozenset()}, {'applicability': None}, {'calculator': None}):
        with pytest.raises((ValueError, TypeError)):
            replace(method, **kwargs)
    for bad_spec, bad_state in ((None, state), (spec, None)):
        with pytest.raises(TypeError):
            method.factors(bad_spec, bad_state)
    with pytest.raises(TypeError):
        replace(method, calculator=lambda *_: 1).factors(spec, state)
    with pytest.raises(ValueError, match='non-unity CTL'):
        replace(method, calculator=lambda *_: p.LiquidCorrectionFactors(D('.99'), 1)).factors(spec, state)
    with pytest.raises(ValueError, match='non-unity CPL'):
        replace(method, calculator=lambda *_: p.LiquidCorrectionFactors(1, D('1.01'))).factors(spec, state)
    with pytest.raises(TypeError):
        p.calculate_petroleum_inventory(Q(1, 'm^3'), free_water_volume=Q(0, 'm^3'),
            bsw_fraction=0, bsw_basis='standard_volume', spec=spec, observed=state, method=None)
    for kwargs in ({'to_reference': 1}, {'method': None}):
        with pytest.raises(TypeError):
            p.correct_liquid_volume(Q(1, 'm^3'), spec=spec, observed=state, **({'method': method} | kwargs))
    with pytest.raises(TypeError):
        p.liquid_density_at_state(spec, state, method=None)
    solver_args = dict(name='oil', product='crude', reference=state, observed=state, method=method)
    with pytest.raises(TypeError):
        p.infer_liquid_reference_density(Q(800, 'kg/m^3'), **(solver_args | {'method': None}))
    for kwargs in ({'relative_tolerance': 1}, {'max_iterations': True}, {'max_iterations': 1.5}, {'max_iterations': 0}):
        with pytest.raises(ValueError):
            p.infer_liquid_reference_density(Q(800, 'kg/m^3'), **solver_args, **kwargs)
    for endpoint in (500, 1200):
        assert p.infer_liquid_reference_density(Q(endpoint, 'kg/m^3'), **solver_args).magnitude == endpoint


def test_liquid_blend_validation(liquid):
    state, spec, bounds, method = liquid
    component = p.LiquidBlendComponent(spec, Q(1, 'tonne'))
    model = p.BlendVolumeModel('additive', 'explicit fixture assumption', p.ideal_blend_volume)
    for kwargs in ({'spec': None}, {'amount': 1}, {'amount': Q(1, 'K')}, {'amount': Q(0, 'kg')},
                   {'kinematic_viscosity': Q(10, 'cSt')}):
        with pytest.raises((ValueError, TypeError)):
            replace(component, **kwargs)
    with pytest.raises(TypeError):
        replace(model, calculator=1)
    for components, model_arg in (((), model), ((None,), model), ((component,), None)):
        with pytest.raises((ValueError, TypeError)):
            p.blend_petroleum(components, volume_model=model_arg)
    with pytest.raises(ValueError):
        p.blend_petroleum((component,), volume_model=model, viscosity_method='refutas_mass')


def test_tank_certificate_dates_and_correlation(liquid):
    points = tuple(p.TankCalibrationPoint(Q(n, 'm'), Q(n * 10, 'm^3'), Q(1, 'm^3')) for n in (0, 1, 2))
    table = p.TankCalibrationTable('tank', 'datum', 'cert', Q(15, 'degC'), points, D(0))
    for kwargs in ({'endpoint_correlation': 2}, {'valid_from': date(2026, 1, 1), 'valid_to': date(2025, 1, 1)}):
        with pytest.raises(ValueError):
            replace(table, **kwargs)
    with pytest.raises(ValueError):
        replace(table, points=(points[0], replace(points[1], volume=Q(0, 'm^3'))))
    for invalid_points in ((points[0],), (points[0], object())):
        with pytest.raises(ValueError, match='at least two explicit calibration points'):
            replace(table, points=invalid_points)
    reading = table.volume_at(Q(.5, 'm'), datum_id='datum', level_standard_uncertainty=Q(0, 'm'))
    assert reading.volume.magnitude == 5
    with pytest.raises(ValueError):
        table.volume_at(Q(.5, 'm'), datum_id='datum', level_standard_uncertainty=Q(0, 'm'), calibration_level_correlation=2)
