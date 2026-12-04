"""Solver numerical safeguards and finite interpolation domains."""
from decimal import Decimal as D
import math
import pint
import pytest
from commodex.core.units import thermodynamics as t, conversions as c
from commodex.core.units.registry import ureg
from tests.core.units.test_dak_solver_guards import arguments

Q = ureg.Quantity


@pytest.mark.parametrize('pairs', [
    [(-1e308, 0), (1e308, 1)],
    [(0, -1e308), (1, 1e308)],
    [(0, 0), (1e-308, 1e308)],
    [(0, 0), (1e308, 1e-308)],
    [(0, 0), (1e308, 1e308), (1.5e308, 1.1e308)],
    [(0, 0), (1e307, 1e307), (8e307, 1.7e308)],
])
def test_interpolation_rejects_unrepresentable_binary64_geometry(pairs):
    with pytest.raises(ValueError, match='finite|positive'):
        t.MonotonicCubicTable(pairs)


@pytest.mark.parametrize('value', [float('nan'), float('inf'), -float('inf')])
def test_interpolation_never_accepts_nonfinite_queries(value):
    table = t.MonotonicCubicTable([(0, 0), (1, 1), (2, 3)])
    with pytest.raises(ValueError):
        table.evaluate(value)
    with pytest.raises(ValueError):
        table.invert(value)


def test_inverse_fallback_is_bounded_when_derivative_is_unusable(monkeypatch):
    table = t.MonotonicCubicTable([(0, 0), (1, 1)])
    calls = []
    def degenerate(t_value, *coefficients):
        calls.append(t_value)
        return 0., 0.
    monkeypatch.setattr(t.MonotonicCubicTable, '_hermite_val_and_deriv', staticmethod(degenerate))
    result = table.invert(.5)
    assert len(calls) == 24
    assert .5 < result < 1


def test_invalid_numeric_subtype_string_is_rejected():
    class MalformedInteger(int):
        def __str__(self):
            return 'not a number'
    with pytest.raises(ValueError, match='finite'):
        t._converters__interpolation_validate_real_scalar(MalformedInteger(1), 'fixture')


@pytest.mark.parametrize('sg', [.5, 1.5])
@pytest.mark.parametrize('co2,h2s', [(0., 0.), (.999, 0.), (0., .999), (.499, .5)])
def test_dak_pseudocritical_bounds_remain_positive(sg, co2, h2s):
    values = arguments()
    values.update(relative_density=sg, co2_mol_frac=co2, h2s_mol_frac=h2s,
                  pressure=Q(0, 'psia'), temperature=Q(600, 'degR'))
    result = t._solve_z_dak(**values)
    assert result.converged and result.value == 1


@pytest.mark.parametrize('raise_on_failure', [False, True])
def test_dak_overflowing_newton_step_reports_failure(monkeypatch, raise_on_failure):
    # An injected coefficient table gives rho0=1, finite f and a tiny negative
    # derivative, so the Newton division overflows. This is a numerical guard
    # fixture and makes no claim about the empirical DAK coefficient set.
    sg = .65
    pc = 756.8 - 131 * sg - 3.6 * sg**2
    tc = 169.2 + 349.5 * sg - 74 * sg**2
    monkeypatch.setattr(c, '_DAK_A', (1e300, 0., 0., 0., 0., -2e300/3, 0., 0., 0., -8e-10, 1.))
    values = arguments()
    values.update(pressure=Q(pc * 2 / .27, 'psia'), temperature=Q(tc * 2, 'degR'),
                  raise_on_nonconvergence=raise_on_failure)
    if raise_on_failure:
        with pytest.raises(t.SolverConvergenceError) as caught:
            t._solve_z_dak(**values)
        result = caught.value.result
    else:
        result = t._solve_z_dak(**values)
    assert not result.converged and math.isnan(result.value)
    assert result.iterations == 1
    assert 'non-finite reduced density' in result.warnings[-1]


def test_dak_reports_clamped_newton_cycle():
    values = arguments()
    values.update(pressure=Q(200, 'psia'), temperature=Q(260, 'degR'), max_iter=5)
    result = t._solve_z_dak(**values)
    assert not result.converged
    assert any('clamped' in warning for warning in result.warnings)


def test_dak_retains_floor_warning_when_tolerance_accepts_clamped_iterate(monkeypatch):
    # Synthetic polynomial f(r)=r+18.5r^2-10r^3-1 has f(1)=8.5,
    # f'(1)=8. The first Newton step is negative, and at the positive floor
    # its residual is about one. A deliberately loose tolerance accepts it.
    # The warning must survive in the converged diagnostics.
    sg = .65
    pc = 756.8 - 131 * sg - 3.6 * sg**2
    tc = 169.2 + 349.5 * sg - 74 * sg**2
    monkeypatch.setattr(c, '_DAK_A', (18.5, 0., 0., 0., 0., -10., 0., 0., 0., 0., 1.))
    values = arguments()
    values.update(pressure=Q(pc * 2 / .27, 'psia'), temperature=Q(tc * 2, 'degR'), tol=2.)
    result = t._solve_z_dak(**values)
    assert result.converged and result.residual <= 2
    assert any('clamped' in warning for warning in result.warnings)


def test_public_solver_rejects_overflow_after_unit_conversion_and_nonbool_flag():
    with pytest.raises(t.SolverDomainError):
        t.solve_z_factor(Q(D('1e1000'), 'Pa'), Q(300, 'K'), method='ideal')
    with pytest.raises(TypeError):
        t.calculate_z_factor(Q(1, 'bar'), Q(300, 'K'), return_result=1)
    with pytest.raises(pint.DimensionalityError):
        t.solve_z_factor(Q(1, 'bar'), Q(300, 'kg'), method='ideal')


def test_interpolation_bounds_and_numeric_result_types():
    table = t.MonotonicCubicTable([(0, 2), (1, 3)])
    assert (table.min_x, table.max_x, table.min_y, table.max_y) == (0, 1, 2, 3)
    match = t._converters__interpolation_match_scalar_type
    assert match(D('1.25')) == 1.25
    assert isinstance(match(D('1.25'), 2.), float)
    assert isinstance(match(1.25, 2., D(2)), D)
