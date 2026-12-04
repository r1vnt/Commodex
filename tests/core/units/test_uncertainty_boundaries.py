"""Covariance orientation, matrix contracts and numerical domain boundaries."""
import commodex.core.units.uncertainty as _domain_uncertainty
from decimal import Decimal as D
import math
import sys
import pytest
import commodex.core.units as u
from commodex.core.units import uncertainty as un


@pytest.mark.parametrize('matrix,expected', [
    (None, None), ({}, None), ({('x','y'):2}, D(2)), ({('y','x'):2}, D(2)),
    ({('x','y'):2,('y','x'):2}, D(2)), ([[1,2],[2,9]], D(2)),
])
def test_covariance_lookup_accepts_either_triangular_orientation(matrix,expected):
    assert un._audit_lookup_pair(matrix, ('x','y'), 0,1,label='test covariance') == expected


@pytest.mark.parametrize('matrix', [{('x','y'):1,('y','x'):2}, [[1,2],[3,9]], [[1]], [[1,2],[2]]])
def test_covariance_lookup_refuses_asymmetry_and_shape_errors(matrix):
    with pytest.raises(ValueError): un._audit_lookup_pair(matrix,('x','y'),0,1,label='test covariance')


@pytest.mark.parametrize('kwargs', [
    {'covariance':{}, 'correlations':{}}, {'standard_uncertainties':{'unknown':1}},
    {'covariance':{('x','unknown'):0}}, {'correlations':{('x','unknown'):0}},
    {'standard_uncertainties':{'x':-1}}, {'covariance':{('x','x'):-1}},
    {'covariance':{('x','x'):2}}, {'correlations':{('x','x'):0}},
    {'covariance':{('x','y'):2}}, {'correlations':{('x','y'):D('1.01')}},
    {'standard_uncertainties':{'x':0,'y':1},'covariance':{('x','y'):D('1e-31')}},
])
def test_uncertainty_rejects_inconsistent_inputs(kwargs):
    arguments = {'standard_uncertainties':{'x':1,'y':1}, **kwargs}
    with pytest.raises(ValueError): un.propagate_uncertainty({'x':2,'y':3}, **arguments)


def test_covariance_diagonals_can_supply_unspecified_sigmas_and_zero_uncertainty():
    result = un.propagate_uncertainty({'x':2,'y':-3}, {}, value=-10, covariance=[[4,1],[1,9]])
    assert result.variance == 85
    assert result.covariance_contribution == -12
    assert float(result.standard_uncertainty) == pytest.approx(math.sqrt(85))
    assert float(result.relative_uncertainty) == pytest.approx(math.sqrt(85)/10)
    independent = un.propagate_uncertainty({'x':2,'y':3},{'x':0,'y':1},covariance={})
    assert independent.variance == 9 and independent.relative_uncertainty is None
    missing = un.propagate_uncertainty({'x':2,'y':3},{'x':1,'y':1},correlations={})
    assert missing.variance == 13


def test_psd_validation_rejects_a_nonzero_offdiagonal_at_zero_pivot():
    with pytest.raises(ValueError,match='positive semi-definite'):
        un._validate_correlation_psd([[D(0),D(1)],[D(1),D(1)]])


@pytest.mark.parametrize('domain', ['upper', 'lower', 'isolated'])
def test_finite_difference_boundary_fallbacks(domain):
    def function(params):
        x = params['x']
        if domain == 'upper' and x > 0 or domain == 'lower' and x < 0 or domain == 'isolated' and x != 0:
            raise ValueError('outside measurement calibration')
        return u.Q_(3*x+2, 'kg')
    result = un.propagate_callable_uncertainty(function, {'x':0, 'unused':2}, {'x':1})
    assert result.value == 2
    assert result.sensitivities['unused'] == 0
    assert result.sensitivities['x'] == (0 if domain == 'isolated' else 3)
    assert result.variance == (0 if domain == 'isolated' else 9)


def test_finite_difference_requires_uncertainties_for_known_parameters():
    with pytest.raises(ValueError,match='missing from inputs'):
        un.propagate_callable_uncertainty(lambda p: 1, {'x':1}, {'unknown':1})


@pytest.mark.parametrize('nominal,sigma,error', [(True,1,TypeError),(1,True,TypeError),(float('nan'),1,ValueError),(1,-1,ValueError),(1,float('inf'),ValueError)])
def test_uncertain_quantities_require_finite_nonboolean_measurements(nominal,sigma,error):
    with pytest.raises(error): _domain_uncertainty.uncertain_quantity(nominal,sigma,'kg')


def test_optional_uncertainty_dependency_reports_installation_requirement(monkeypatch):
    monkeypatch.setitem(sys.modules,'uncertainties',None)
    with pytest.raises(ImportError,match=r'commodex\[uncertainty\]'):
        _domain_uncertainty.uncertain_quantity(1,.1,'kg')
