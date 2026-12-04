"""DAK applicability and numerical-failure diagnostics with explicit fault injection."""
from decimal import Decimal as D
import math
import pytest
import commodex.core.units as u
from commodex.core.units import conversions as c, thermodynamics as t


def arguments(**changes):
    return dict(pressure=u.Q_(100,'psia'),temperature=u.Q_(600,'degR'),relative_density=.65,
        co2_mol_frac=0.,h2s_mol_frac=0.,molar_composition=None,tol=1e-12,max_iter=100,
        raise_on_nonconvergence=False,**changes)


@pytest.mark.parametrize('changes,error', [({'relative_density':True},TypeError),({'relative_density':'0.65'},TypeError),
    ({'relative_density':.49},t.SolverDomainError),({'relative_density':1.51},t.SolverDomainError),
    ({'co2_mol_frac':True},TypeError),({'h2s_mol_frac':'0'},TypeError),({'co2_mol_frac':-1},t.SolverDomainError),
    ({'co2_mol_frac':.6,'h2s_mol_frac':.4},t.SolverDomainError),
    ({'temperature':u.Q_(100,'degR')},t.SolverDomainError),({'temperature':u.Q_(3000,'degR')},t.SolverDomainError),
    ({'pressure':u.Q_(30000,'psia')},t.SolverDomainError),({'pressure':u.Q_(-1,'psia')},t.SolverDomainError),
    ({'pressure':u.Q_(1000,'psia'),'temperature':u.Q_(300,'degR')},t.SolverDomainError),
    ({'molar_composition':{'H2':D(1)}},t.SolverDomainError),
])
def test_dak_local_applicability_bounds(changes,error):
    values = arguments()
    values.update(changes)
    with pytest.raises(error): t._solve_z_dak(**values)


def test_dak_zero_pressure_and_applicability_warnings_are_explicit():
    values = arguments()
    values['pressure'] = u.Q_(0,'psia')
    result = t._solve_z_dak(**values)
    assert result.value == 1 and result.iterations == 0 and result.residual == 0
    values['pressure'] = u.Q_(10,'psia')
    values['temperature'] = u.Q_(1500,'degR')
    result = t._solve_z_dak(**values)
    assert any('below' in warning for warning in result.warnings)
    assert any('ceiling' in warning for warning in result.warnings)
    values = arguments()
    values['co2_mol_frac'] = .3
    result = t._solve_z_dak(**values)
    assert any('Sour-gas' in warning for warning in result.warnings)


@pytest.mark.parametrize('raise_on_failure',[False,True])
@pytest.mark.parametrize('failure_stage',['initial','iteration','overflow'])
def test_dak_nonfinite_arithmetic_never_claims_convergence(monkeypatch,raise_on_failure,failure_stage):
    exponential = math.exp
    calls = 0
    def faulty_exp(value):
        nonlocal calls
        calls += 1
        if failure_stage == 'initial' or calls >= 2:
            if failure_stage == 'overflow': raise OverflowError('injected floating overflow')
            return float('nan')
        return exponential(value)
    monkeypatch.setattr(t.math,'exp',faulty_exp)
    values = arguments()
    values['raise_on_nonconvergence'] = raise_on_failure
    if raise_on_failure:
        with pytest.raises(t.SolverConvergenceError) as caught: t._solve_z_dak(**values)
        result = caught.value.result
    else:
        result = t._solve_z_dak(**values)
    assert not result.converged and math.isnan(result.value) and math.isinf(result.residual)
    assert result.iterations == (0 if failure_stage == 'initial' else 1)
    assert result.warnings


@pytest.mark.parametrize('raise_on_failure',[False,True])
def test_dak_singular_derivative_has_recoverable_diagnostics(monkeypatch,raise_on_failure):
    # A corrupted coefficient set creates an analytically singular quadratic
    # at the initial reduced density; this tests the guard, not DAK physics.
    sg = .65
    pseudopressure = 756.8-131*sg-3.6*sg**2
    pseudotemperature = 169.2+349.5*sg-74*sg**2
    initial_density = .27*(100/pseudopressure)/(600/pseudotemperature)
    coefficients = (-1/(2*initial_density),0.,0.,0.,0.,0.,0.,0.,0.,0.,1.)
    monkeypatch.setattr(c,'_DAK_A',coefficients)
    values = arguments()
    values['raise_on_nonconvergence'] = raise_on_failure
    if raise_on_failure:
        with pytest.raises(t.SolverConvergenceError) as caught: t._solve_z_dak(**values)
        result = caught.value.result
    else:
        result = t._solve_z_dak(**values)
    assert not result.converged and result.iterations == 1
    assert result.residual == pytest.approx(initial_density/2)
    assert any('singular' in warning for warning in result.warnings)
