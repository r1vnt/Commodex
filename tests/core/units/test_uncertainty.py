"""Independent matrix algebra and seeded Monte Carlo checks of first-order uncertainty."""
import commodex.core.units.uncertainty as _domain_uncertainty
from decimal import Decimal as D
import math
import random
import pytest
import commodex.core.units as u


def test_correlated_uncertainty_matches_seeded_monte_carlo_and_independent_formula():
    rng = random.Random(9173)
    sigma_x, sigma_y, rho = 2., 3., .4
    samples = []
    for _ in range(40000):
        z1, z2 = rng.gauss(0,1), rng.gauss(0,1)
        x, y = sigma_x*z1, sigma_y*(rho*z1+math.sqrt(1-rho*rho)*z2)
        samples.append(2*x-3*y)
    mean = sum(samples)/len(samples)
    observed = math.sqrt(sum((value-mean)**2 for value in samples)/(len(samples)-1))
    expected = math.sqrt((2*sigma_x)**2+(-3*sigma_y)**2+2*2*(-3)*rho*sigma_x*sigma_y)
    result = _domain_uncertainty.propagate_uncertainty({"x":2,"y":-3},{"x":sigma_x,"y":sigma_y},correlations={('x','y'):rho})
    assert float(result.standard_uncertainty) == pytest.approx(expected, rel=1e-14)
    assert observed == pytest.approx(expected, rel=.025)


@pytest.mark.parametrize("matrix", [[[1,2],[0,1]], [[1,2],[2,1]], [[-1,0],[0,1]], [[1]], [[1,float('nan')],[float('nan'),1]]])
def test_covariance_matrix_validation_rejects_asymmetry_negative_variance_and_non_psd(matrix):
    with pytest.raises((ValueError, ArithmeticError)):
        _domain_uncertainty.propagate_uncertainty({"x":1,"y":1},{"x":1,"y":1},covariance=matrix)


def test_absolute_relative_uncertainty_and_result_reproducibility():
    first = u.convert(u.Q_(D(10),"kg"),"g", return_metadata=True, uncertainties={"quantity":D(".1")})
    second = u.convert(u.Q_(D(10),"kg"),"g", return_metadata=True, uncertainties={"quantity":D(".1")})
    assert first.quantity == second.quantity
    assert first.uncertainty == D(100)
    assert first.uncertainty / first.quantity.magnitude == D(".01")


def test_indefinite_three_dimensional_matrix_is_rejected_even_for_positive_projection():
    matrix=[[1,-.75,-.75],[-.75,1,-.75],[-.75,-.75,1]]
    with pytest.raises(ValueError,match='positive semi-definite'):
        _domain_uncertainty.propagate_uncertainty({'a':1,'b':0,'c':0},{'a':1,'b':1,'c':1},correlations=matrix)


def test_singular_and_ill_scaled_valid_covariance_matrices_are_accepted():
    singular=_domain_uncertainty.propagate_uncertainty({'a':1,'b':-1},{'a':1,'b':1},correlations=[[1,1],[1,1]])
    assert singular.standard_uncertainty == 0
    scaled=_domain_uncertainty.propagate_uncertainty({'a':1,'b':1},{'a':D('1e-30'),'b':1},correlations=[[1,D('.1')],[D('.1'),1]])
    assert scaled.standard_uncertainty > 0


def test_second_order_nonlinear_uncertainty_captures_hessian_bias_and_variance():
    # For f(x) = x^2 at x0 = 0 with sigma = 2:
    # First-order gradient is 0 (so 1st-order variance = 0),
    # Exact E[X^2] = sigma^2 = 4 -> 2nd-order mean_shift = 0.5 * 2 * 4 = 4,
    # Exact Var[X^2] = 2 * sigma^4 = 32 -> 2nd-order variance term = 0.5 * (2 * 4)^2 = 32!
    nl = _domain_uncertainty.propagate_nonlinear_uncertainty(
        lambda p: p["x"] * p["x"],
        {"x": D(0)},
        {"x": D(2)},
    )
    assert float(nl.first_order_variance) == pytest.approx(0.0, abs=1e-9)
    assert float(nl.mean_shift) == pytest.approx(4.0, rel=1e-5)
    assert float(nl.second_order_variance_term) == pytest.approx(32.0, rel=1e-4)
    assert float(nl.standard_uncertainty) == pytest.approx(math.sqrt(32.0), rel=1e-4)

    # Correlated 2-variable product f(x, y) = x * y with rho = 0.5 -> E[XY] - x0*y0 = rho * sx * sy
    nl_xy = _domain_uncertainty.propagate_nonlinear_uncertainty(
        lambda p: p["x"] * p["y"],
        {"x": D(10), "y": D(20)},
        {"x": D(2), "y": D(3)},
        correlations={("x", "y"): D("0.5")},
    )
    assert float(nl_xy.mean_shift) == pytest.approx(0.5 * 2.0 * 3.0, rel=1e-4)


def test_interval_arithmetic_and_interval_assay_conversion():
    iv_a = _domain_uncertainty.IntervalValue(D(10), D(12))
    iv_b = _domain_uncertainty.IntervalValue(D(2), D(4))
    assert iv_a.midpoint == D(11) and iv_a.width == D(2) and iv_a.radius == D(1)
    assert iv_a.contains(D("10.5"))
    assert (iv_a + iv_b) == _domain_uncertainty.IntervalValue(D(12), D(16))
    assert (iv_a - iv_b) == _domain_uncertainty.IntervalValue(D(6), D(10))
    assert (iv_a * iv_b) == _domain_uncertainty.IntervalValue(D(20), D(48))
    assert (iv_a / iv_b) == _domain_uncertainty.IntervalValue(D("2.5"), D(6))
    with pytest.raises(ZeroDivisionError):
        _ = iv_a / _domain_uncertainty.IntervalValue(D(-1), D(1))
    with pytest.raises(ValueError):
        _domain_uncertainty.IntervalValue(D(5), D(3))

    iq = _domain_uncertainty.convert_interval_assay(
        u.Q_(D(1000), "bbl"),
        "metric_ton",
        assay=u.CrudeAssay.brent(),
        intervals={"api_gravity": (D("37.5"), D("39.0"))},
    )
    nominal_mt = u.convert(u.Q_(D(1000), "bbl"), "metric_ton", assay=u.CrudeAssay.brent()).magnitude
    assert iq.interval.contains(nominal_mt)
    assert iq.lower_quantity.magnitude < iq.upper_quantity.magnitude


def test_probability_distributions_and_correlated_copula_assay_propagation():
    norm = _domain_uncertainty.NormalDistribution(mean=38.3, std=0.4, lower=35.0, upper=42.0)
    lnorm = _domain_uncertainty.LogNormalDistribution(mu=0.0, sigma=0.1)
    unif = _domain_uncertainty.UniformDistribution(low=10.0, high=20.0)
    tri = _domain_uncertainty.TriangularDistribution(low=8.0, mode=10.0, high=14.0)
    pert = _domain_uncertainty.BetaPertDistribution(low=8.0, mode=10.0, high=14.0)

    assert 35.0 <= norm.inverse_cdf(0.5) <= 42.0
    assert lnorm.inverse_cdf(0.5) == pytest.approx(1.0, rel=1e-6)
    assert unif.inverse_cdf(0.25) == pytest.approx(12.5)
    assert 8.0 < tri.inverse_cdf(0.5) < 14.0
    assert 8.0 < pert.inverse_cdf(0.5) < 14.0

    # Correlated quantity + API gravity propagation via Gaussian copula
    res = _domain_uncertainty.propagate_assay_distributions(
        u.Q_(D(1000), "bbl"),
        "metric_ton",
        assay=u.CrudeAssay.brent(),
        distributions={
            "quantity": _domain_uncertainty.NormalDistribution(1000.0, 10.0, lower=900.0),
            "api_gravity": _domain_uncertainty.BetaPertDistribution(37.5, 38.3, 39.2),
        },
        correlations={("quantity", "api_gravity"): -0.4},
        samples=200,
        seed=123,
    )
    assert res.sample_count == 200
    assert res.minimum <= res.p05 <= res.p50 <= res.p95 <= res.maximum
    assert res.standard_uncertainty > 0

