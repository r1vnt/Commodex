"""Solver diagnostics, declared backend domains and interpolation invariants."""
import commodex.core.units.thermodynamics as _domain_thermodynamics
import commodex.core.units.composition as _domain_composition
from dataclasses import replace
from decimal import Decimal as D
import math
import pytest
import commodex.core.units as u
from commodex.core.units import thermodynamics as t


@pytest.mark.parametrize('changes,error', [({'value': True}, TypeError), ({'converged': 1}, TypeError), ({'value': float('nan')}, ValueError), ({'iterations': -1}, ValueError), ({'iterations': True}, ValueError), ({'residual': D(0)}, TypeError), ({'residual': -1}, ValueError), ({'residual': float('inf')}, ValueError), ({'method': ''}, ValueError), ({'backend_version': ''}, ValueError), ({'warnings': 'warning'}, TypeError)])
def test_solver_diagnostics_cannot_report_invalid_success(changes, error):
    values = dict(value=1., converged=True, iterations=0, residual=0., method='ideal', backend_version=None)
    values.update(changes)
    with pytest.raises(error): _domain_thermodynamics.SolverResult(**values)


def test_unconverged_diagnostics_and_provenance_are_preserved():
    result = _domain_thermodynamics.SolverResult(float('nan'), False, 12, float('inf'), ' DAK ', ' test-version ', ['iteration limit'])
    assert not result.converged and math.isnan(float(result)) and math.isinf(result.residual)
    assert result.method == 'DAK' and result.backend_version == 'test-version'
    assert result.warnings == ('iteration limit',)


def backend():
    return t.builtin_gas_backend('ideal', temperature_range=(u.Q_(200, 'K'), u.Q_(400, 'K')),
                                 pressure_range=(u.Q_(1, 'kPa'), u.Q_(10000, 'kPa')))


@pytest.mark.parametrize('changes,error', [({'temperature_range': (u.Q_(300, 'K'),)}, ValueError), ({'pressure_range': (u.Q_(100, 'kPa'), u.Q_(10, 'kPa'))}, ValueError), ({'components': frozenset()}, ValueError), ({'components': frozenset({'unknown species'})}, ValueError), ({'z_calculator': 1}, TypeError), ({'ideal': 1}, TypeError)])
def test_backend_contract_rejects_invalid_domains_and_callbacks(changes, error):
    with pytest.raises(error): replace(backend(), **changes)


def test_backend_refuses_incomplete_recipes_and_unsupported_components():
    model = backend()
    with pytest.raises(TypeError): model.validate({'CH4': 1}, u.Q_(300, 'K'), u.Q_(100, 'kPa'))
    with pytest.raises(ValueError, match='does not support'):
        replace(model, components=frozenset({'CH4'})).validate(_domain_composition.GasComposition({'CO2': 1}), u.Q_(300, 'K'), u.Q_(100, 'kPa'))


def test_backend_requires_declared_capabilities_and_consistent_reference_metadata():
    model, composition = backend(), _domain_composition.GasComposition({'CH4': 1})
    reference = u.GasReferenceConditions(u.Q_(300, 'K'), u.Q_(100, 'kPa'), water_mole_fraction=D(0))
    assert model.z_factor(composition, reference) == D(1)
    with pytest.raises(ValueError, match='water fraction'):
        model.z_factor(composition.with_water(D('.01')), reference)
    with pytest.raises(ValueError, match='does not provide gas compressibility'):
        replace(model, z_calculator=None).z_factor(composition, reference)
    for value in (D(0), D(2)):
        with pytest.raises(ValueError, match='invalid compressibility'):
            replace(model, z_calculator=lambda c, r: value).z_factor(composition, reference)
    with pytest.raises(ValueError, match='does not provide liquid density'):
        model.liquid_density(composition, u.LiquidState(u.Q_(300, 'K'), u.Q_(100, 'kPa')))


def test_water_model_domains_are_enforced_without_extrapolation():
    model = t.ideal_water_saturation_model()
    with pytest.raises(ValueError): replace(model, temperature_range=(u.Q_(300, 'K'), u.Q_(200, 'K')))
    with pytest.raises(TypeError): replace(model, saturation_calculator=None)
    reference = u.GasReferenceConditions(u.Q_(300, 'K'), model.pressure_range[1] * 2)
    with pytest.raises(ValueError, match='outside water-model applicability'):
        model.saturate(_domain_composition.GasComposition({'CH4': 1}), reference)
    with pytest.raises(ValueError, match='outside water-model applicability'):
        model.dew_point(_domain_composition.GasComposition({'CH4': 1}).with_water(D('.01')), model.pressure_range[1] * 2)


@pytest.mark.parametrize('pairs', [[], [(0, 0)], [(0, 0), (0, 1)], [(0, 0), (1, 0)], [(0, 0), (float('inf'), 1)]])
def test_interpolation_requires_finite_strictly_increasing_knots(pairs):
    with pytest.raises(ValueError): t.MonotonicCubicTable(pairs)


def test_two_knot_interpolation_matches_an_independent_linear_equation():
    table = t.MonotonicCubicTable([(0, 3), (10, 23)])
    for x in (0, .25, 1, 7.5, 10):
        assert table.evaluate(x) == pytest.approx(2*x + 3, rel=1e-14)
        assert table.invert(2*x + 3) == pytest.approx(x, abs=1e-13)
    for x in (-1, 11):
        with pytest.raises(ValueError): table.evaluate(x)
    for y in (2, 24):
        with pytest.raises(ValueError): table.invert(y)


@pytest.mark.parametrize('pairs', [[(0, 0), (1, 1), (2, 100)], [(0, 0), (1, 99), (2, 100)]])
def test_shape_preservation_and_inverse_near_flat_endpoint_slopes(pairs):
    table = t.MonotonicCubicTable(pairs)
    values = [table.evaluate(i/100) for i in range(201)]
    assert all(left <= right for left, right in zip(values, values[1:]))
    for x in (.01, .1, .5, 1., 1.5, 1.9, 1.99):
        assert table.invert(table.evaluate(x)) == pytest.approx(x, abs=2e-11)
