"""Comprehensive tests for Section 35: Numerical Infrastructure (payoffs/numerical/)."""

from __future__ import annotations

import importlib
import math
from decimal import Decimal

import pytest

from commodex.core.conventions.enums import RoundingMode
from commodex.instruments.payoffs.conditional.comparison import ComparisonOperator
from commodex.instruments.payoffs.numerical import (
    ANALYTICAL_FLOAT64_POLICY,
    CONTRACTUAL_DECIMAL_POLICY,
    DEFAULT_BACKEND_REGISTRY,
    HAS_NUMPY,
    ComparisonContext,
    DecimalBackend,
    DivisionByZeroPolicy,
    Float64Backend,
    MixedNumericalTypeError,
    MixedTypePolicy,
    NonFinitePolicy,
    NonFiniteValueError,
    NumericalBackendKind,
    NumericalBackendRegistry,
    NumericalDomainError,
    NumericalOverflowError,
    NumericalPolicy,
    NumericalTolerance,
    NumericalUnderflowError,
    NumPyArrayBackend,
    OverflowPolicy,
    UnderflowPolicy,
    VectorArrayBackend,
    apply_numerical_rounding,
    clip_sequence,
    clip_value,
    coerce_numerical_pair,
    compare_contractual_exact,
    decimal_context,
    exact_decimal_sum,
    handle_non_finite,
    handle_overflow,
    handle_underflow,
    is_numerically_close,
    mask_non_finite_sequence,
    negative_part,
    neumaier_float_sum,
    positive_part,
    safe_divide,
    safe_exp,
    safe_ln,
    safe_log10,
    safe_log1p,
    safe_power,
    safe_sqrt,
    stable_covariance,
    stable_expm1,
    stable_hypot,
    stable_logsumexp,
    stable_mean,
    stable_sum,
    stable_variance,
    to_exact_decimal,
    validate_numerical_policy,
    validate_numerical_sequence,
)

# ---------------------------------------------------------------------------
# 1. All 20 Section 35.1 modules importable
# ---------------------------------------------------------------------------
_NUMERICAL_MODULES = (
    "__init__",
    "types",
    "policies",
    "decimal_backend",
    "float_backend",
    "array_backend",
    "precision",
    "rounding",
    "tolerances",
    "numerical_domains",
    "stable_arithmetic",
    "safe_division",
    "safe_logarithm",
    "safe_power",
    "summation",
    "clipping",
    "overflow",
    "non_finite",
    "conversion",
    "validation",
)


@pytest.mark.parametrize("mod_name", _NUMERICAL_MODULES)
def test_all_20_numerical_modules_importable(mod_name: str) -> None:
    fq = (
        "commodex.instruments.payoffs.numerical"
        if mod_name == "__init__"
        else f"commodex.instruments.payoffs.numerical.{mod_name}"
    )
    assert importlib.import_module(fq) is not None


# ---------------------------------------------------------------------------
# 2. Section 35.3 Critical Distinction: Numerical Tolerance vs Contractual Exact
# ---------------------------------------------------------------------------
def test_contractual_exact_never_triggers_from_numerical_epsilon() -> None:
    """Digital at precisely USD 75 MUST NOT trigger at USD 74.9999 due to numerical tolerance."""
    assert not compare_contractual_exact(Decimal("74.9999"), ComparisonOperator.GE, Decimal("75"))
    assert compare_contractual_exact(Decimal("75.0000"), ComparisonOperator.GE, Decimal("75"))

    # Numerical approximation check works in ANALYTICAL_APPROXIMATION mode
    tol = NumericalTolerance(abs_tol=Decimal("1e-3"), rel_tol=Decimal("0"))
    assert is_numerically_close(74.9999, 75.0, tolerance=tol, context=ComparisonContext.ANALYTICAL_APPROXIMATION)

    # Attempting numerical tolerance check under CONTRACTUAL_EXACT MUST raise!
    with pytest.raises(ValueError, match="CONTRACTUAL_EXACT"):
        is_numerically_close(74.9999, 75.0, tolerance=tol, context=ComparisonContext.CONTRACTUAL_EXACT)


# ---------------------------------------------------------------------------
# 3. Domain Validation, Division by Zero, Non-Finite, Overflow, Underflow
# ---------------------------------------------------------------------------
def test_domain_checks_div_zero_non_finite_overflow_underflow() -> None:
    # Division by zero policies
    with pytest.raises(NumericalDomainError, match="Division by zero"):
        safe_divide(Decimal("10"), Decimal("0"))
    assert safe_divide(Decimal("10"), Decimal("0"), zero_policy=DivisionByZeroPolicy.RETURN_ZERO) == Decimal("0")
    assert safe_divide(Decimal("10"), Decimal("0"), zero_policy=DivisionByZeroPolicy.RETURN_NONE) is None
    assert math.isnan(float(safe_divide(10.0, 0.0, zero_policy=DivisionByZeroPolicy.RETURN_NAN)))  # type: ignore[arg-type]

    # Logarithm & square root & power domain checks
    with pytest.raises(NumericalDomainError):
        safe_ln(Decimal("0"))
    with pytest.raises(NumericalDomainError):
        safe_ln(Decimal("-5"))
    with pytest.raises(NumericalDomainError):
        safe_log10(0.0)
    with pytest.raises(NumericalDomainError):
        safe_sqrt(Decimal("-0.01"))
    with pytest.raises(NumericalDomainError):
        safe_power(Decimal("-4"), Decimal("0.5"))
    with pytest.raises(NumericalDomainError):
        safe_power(Decimal("0"), Decimal("-1"))

    assert safe_sqrt(Decimal("9")) == Decimal("3")
    assert safe_power(Decimal("-2"), Decimal("3")) == Decimal("-8")

    # NaN & Infinity policies
    with pytest.raises(NonFiniteValueError):
        handle_non_finite(float("nan"), policy=NonFinitePolicy.REJECT)
    with pytest.raises(NonFiniteValueError):
        handle_non_finite(Decimal("Infinity"), policy=NonFinitePolicy.REJECT)
    assert handle_non_finite(Decimal("Infinity"), policy=NonFinitePolicy.ALLOW_INFINITY) == Decimal("Infinity")
    assert mask_non_finite_sequence([1.0, float("nan"), float("inf"), 2.0]) == (1.0, None, None, 2.0)

    # Overflow & underflow
    with pytest.raises(NumericalOverflowError):
        safe_exp(1000.0)
    assert handle_overflow(Decimal("500"), max_magnitude=Decimal("100"), policy=OverflowPolicy.CLIP) == Decimal("100")

    assert handle_underflow(1e-310, policy=UnderflowPolicy.FLUSH_TO_ZERO) == 0.0
    assert handle_underflow(1e-310, policy=UnderflowPolicy.PRESERVE_SUBNORMAL) == 1e-310
    with pytest.raises(NumericalUnderflowError):
        handle_underflow(1e-310, policy=UnderflowPolicy.RAISE)


# ---------------------------------------------------------------------------
# 4. Cancellation-Resistant Summation & Stable Arithmetic
# ---------------------------------------------------------------------------
def test_cancellation_resistant_summation_and_stable_arithmetic() -> None:
    # Naive float sum of [1e16, 1.0, -1e16] loses 1.0 completely; Neumaier preserves exact 1.0!
    assert neumaier_float_sum([1e16, 1.0, -1e16]) == 1.0
    assert exact_decimal_sum([Decimal("1e16"), Decimal("1"), Decimal("-1e16")]) == Decimal("1")
    assert stable_sum([Decimal("0.1"), Decimal("0.2")]) == Decimal("0.3")
    assert stable_mean([Decimal("10"), Decimal("20")], weights=[Decimal("1"), Decimal("3")]) == Decimal("17.5")

    # Welford variance resists catastrophic cancellation on large-mean commodity prices
    large_prices = [1e9 + 1.0, 1e9 + 2.0, 1e9 + 3.0]
    var_f = stable_variance(large_prices, ddof=0)
    assert is_numerically_close(var_f, 2.0 / 3.0, tolerance=NumericalTolerance(abs_tol=Decimal("1e-12")))
    assert stable_covariance([1.0, 2.0, 3.0], [2.0, 4.0, 6.0], ddof=1) == pytest.approx(2.0)

    # log1p & expm1 precision near zero
    assert is_numerically_close(safe_log1p(1e-12), 1e-12, tolerance=NumericalTolerance(rel_tol=Decimal("1e-10")))
    assert is_numerically_close(stable_expm1(1e-12), 1e-12, tolerance=NumericalTolerance(rel_tol=Decimal("1e-10")))
    assert stable_hypot(3.0, 4.0) == 5.0
    assert stable_logsumexp([1000.0, 1000.0]) == pytest.approx(1000.0 + math.log(2.0))


# ---------------------------------------------------------------------------
# 5. Controlled Mixed-Type Conversion, Precision, Rounding, Clipping
# ---------------------------------------------------------------------------
def test_mixed_types_rounding_precision_and_clipping() -> None:
    with pytest.raises(MixedNumericalTypeError):
        to_exact_decimal(1.25)
    assert to_exact_decimal(1.25, allow_float=True) == Decimal("1.25")

    with pytest.raises(MixedNumericalTypeError):
        coerce_numerical_pair(Decimal("10"), 2.5, policy=MixedTypePolicy.STRICT_REJECT)
    assert coerce_numerical_pair(Decimal("10"), 2.5, policy=MixedTypePolicy.PROMOTE_TO_DECIMAL) == (
        Decimal("10"),
        Decimal("2.5"),
    )
    assert coerce_numerical_pair(Decimal("10"), 2.5, policy=MixedTypePolicy.PROMOTE_TO_FLOAT64) == (10.0, 2.5)

    with decimal_context(precision=10, rounding_mode=RoundingMode.HALF_UP) as ctx:
        assert ctx.prec == 10
    assert apply_numerical_rounding(Decimal("2.5"), decimals=0, rounding_mode=RoundingMode.HALF_EVEN) == Decimal("2")
    assert apply_numerical_rounding(Decimal("2.5"), decimals=0, rounding_mode=RoundingMode.HALF_UP) == Decimal("3")

    assert clip_value(Decimal("15"), lower=Decimal("0"), upper=Decimal("10")) == Decimal("10")
    assert clip_sequence([-5, 3, 12], lower=0, upper=10) == (0, 3, 10)
    assert positive_part(Decimal("-3")) == Decimal("0") and negative_part(Decimal("-3")) == Decimal("3")


# ---------------------------------------------------------------------------
# 6. Decimal, Float64, VectorArray Backends & Registry + Validation
# ---------------------------------------------------------------------------
def test_backends_equivalence_registry_and_validation() -> None:
    dec_b = DecimalBackend()
    flt_b = Float64Backend()
    vec_dec = VectorArrayBackend(scalar_backend=dec_b)
    vec_flt = VectorArrayBackend(scalar_backend=flt_b)

    # Call payoff Q * max(S - K, 0) across scenarios matches exactly between Decimal scalar & VectorArray!
    spots_d = [Decimal("65"), Decimal("75"), Decimal("90")]
    k_d = Decimal("75")
    q_d = Decimal("100")

    ref_payoffs = tuple(dec_b.mul(q_d, dec_b.positive_part(dec_b.sub(s, k_d))) for s in spots_d)
    vec_d_payoffs = vec_dec.mul(q_d, vec_dec.positive_part(vec_dec.sub(spots_d, k_d)))
    vec_f_payoffs = vec_flt.mul(100.0, vec_flt.positive_part(vec_flt.sub([65.0, 75.0, 90.0], 75.0)))

    assert ref_payoffs == (Decimal("0"), Decimal("0"), Decimal("1500"))
    assert vec_d_payoffs == ref_payoffs
    assert all(is_numerically_close(vf, vd) for vf, vd in zip(vec_f_payoffs, ref_payoffs, strict=True))

    # Registry & custom backend support
    assert "decimal" in DEFAULT_BACKEND_REGISTRY.list_backends()
    reg = NumericalBackendRegistry()
    reg.register("my_custom", DecimalBackend())
    assert reg.get("my_custom").kind is NumericalBackendKind.DECIMAL

    if not HAS_NUMPY:
        with pytest.raises(ImportError, match="NumPy is not installed"):
            NumPyArrayBackend()

    # Policy & sequence validation
    assert validate_numerical_policy(CONTRACTUAL_DECIMAL_POLICY).is_valid
    assert validate_numerical_policy(ANALYTICAL_FLOAT64_POLICY).is_valid
    bad_pol = NumericalPolicy(
        backend=NumericalBackendKind.DECIMAL,
        non_finite=NonFinitePolicy.ALLOW_INFINITY,
        comparison_context=ComparisonContext.CONTRACTUAL_EXACT,
    )
    assert not validate_numerical_policy(bad_pol).is_valid
    assert not validate_numerical_sequence([1.0, float("nan")]).is_valid
