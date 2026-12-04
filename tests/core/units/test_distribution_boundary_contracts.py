"""Covariance and probability boundaries with analytical oracles."""
from decimal import Decimal as D
import random

import pytest

from commodex.core.units import uncertainty as u
from commodex.core.units.registry import Q_


@pytest.mark.parametrize('sigmas,cov,corr,message', [
    ({'a': 1, 'b': 1}, {}, {}, 'either covariance'),
    ({'a': -1}, None, None, 'non-negative'),
    ({'a': 1, 'b': 1}, None, {('a', 'b'): 2}, 'must lie'),
    ({'a': 0, 'b': 1}, {('a', 'b'): 1}, None, 'zero standard uncertainty'),
])
def test_full_covariance_rejects_incoherent_inputs(sigmas, cov, corr, message):
    with pytest.raises(ValueError, match=message):
        u._build_full_covariance_matrix(tuple(sigmas), sigmas, cov, corr)


@pytest.mark.parametrize('cov,corr,offdiagonal', [
    ({('a', 'b'): D('.2')}, None, D('.2')), ({}, None, D(0)),
    (None, {('a', 'b'): D('.5')}, D(1)), (None, {}, D(0)), (None, None, D(0)),
])
def test_full_covariance_converts_correlations_to_covariances(cov, corr, offdiagonal):
    assert u._build_full_covariance_matrix(('a', 'b'), {'a': 1, 'b': 2}, cov, corr) == [
        [D(1), offdiagonal], [offdiagonal, D(4)]]


def test_nonlinear_unknown_parameter_is_rejected_before_evaluation():
    with pytest.raises(ValueError, match='keys missing'):
        u.propagate_nonlinear_uncertainty(lambda p: p['a'], {'a': 1}, {'b': 1})


def test_degenerate_intervals_and_quantity_midpoint_remain_exact():
    result = u.propagate_interval(lambda p: Q_(p['a'] + p['b'], 'kg'),
                                  {'a': (2, 2), 'b': (3, 5)}, subdivisions=3)
    assert (result.lower, result.upper) == (D(5), D(7))
    assert u.IntervalQuantity(5, 7, 'kg').midpoint_quantity == Q_(D(6), 'kg')
    with pytest.raises(ValueError, match='subdivisions'):
        u.propagate_interval(lambda p: 0, {'a': (0, 1)}, subdivisions=1)
    with pytest.raises(ValueError, match='non-empty'):
        u.propagate_interval(lambda p: 0, {})


@pytest.mark.parametrize('cls,args', [
    (u.NormalDistribution, (float('nan'), 1)), (u.NormalDistribution, (0, -1)),
    (u.NormalDistribution, (0, 1, 2, 1)),
    (u.LogNormalDistribution, (0, -1)), (u.LogNormalDistribution, (float('inf'), 1)),
    (u.UniformDistribution, (2, 1)), (u.UniformDistribution, (0, float('inf'))),
    (u.TriangularDistribution, (0, float('nan'), 1)),
    (u.TriangularDistribution, (0, 2, 1)), (u.TriangularDistribution, (1, 1, 1)),
    (u.BetaPertDistribution, (0, float('nan'), 1)),
    (u.BetaPertDistribution, (0, 2, 1)), (u.BetaPertDistribution, (0, .5, 1, 0)),
])
def test_distribution_parameters_reject_nonphysical_domains(cls, args):
    with pytest.raises(ValueError):
        cls(*args)


def test_distribution_protocol_and_analytical_quantiles():
    with pytest.raises(NotImplementedError):
        u.ParameterDistribution().inverse_cdf(.5)
    normal = u.NormalDistribution(0, 1, -.5, .5)
    assert normal.sample_from_standard_normal(-2) == -.5
    assert normal.sample_from_standard_normal(2) == .5
    assert normal.inverse_cdf(.5) == 0
    assert u.NormalDistribution(1, 0).sample_from_standard_normal(100) == 1
    assert u._build_full_covariance_matrix(('a', 'b'), {'a': 0, 'b': 1}, {}, None) == [[D(0), D(0)], [D(0), D(1)]]
    triangular = u.TriangularDistribution(0, .5, 1)
    assert triangular.inverse_cdf(.125) == .25
    assert triangular.inverse_cdf(.875) == .75
    pert = u.BetaPertDistribution(0, .5, 1)
    assert pert.sample_beta(random.Random(42)) == random.Random(42).betavariate(3, 3)
    assert pert.inverse_cdf(.5) == pytest.approx(.5, abs=.001)
    assert u._cholesky_factor([[D(1), D(1), D(0)], [D(1), D(1), D(0)],
                              [D(0), D(0), D(1)]]) == [[1., 0., 0.], [1., 0., 0.], [0., 0., 1.]]


@pytest.mark.parametrize('options,message', [({'samples': 9}, 'samples'),
                                            ({'distributions': {}}, 'non-empty')])
def test_distribution_propagation_requires_observations(options, message):
    args = dict(assay=None, distributions={'quantity': u.UniformDistribution(1, 2)})
    args.update(options)
    with pytest.raises(ValueError, match=message):
        u.propagate_assay_distributions(Q_(1, 'kg'), 'kg', **args)


@pytest.mark.parametrize('correlations', [None, {}, {('quantity', 'density'): D('.5')},
                                        {('quantity', 'density'): D(2)}])
def test_assay_copula_correlations_are_explicit_and_reproducible(correlations):
    from commodex.core.units.assays.energy.petroleum import CrudeAssay
    args = dict(assay=CrudeAssay.brent(), distributions={
        'quantity': u.NormalDistribution(100, 0), 'density': u.NormalDistribution(800, 0)},
        correlations=correlations, samples=10, seed=42)
    if correlations and next(iter(correlations.values())) > 1:
        with pytest.raises(ValueError, match='must lie'):
            u.propagate_assay_distributions(Q_(100, 'kg'), 'm^3', **args)
    else:
        result = u.propagate_assay_distributions(Q_(100, 'kg'), 'm^3', **args)
        assert result.mean == D('.125')
        assert result.standard_uncertainty == 0
