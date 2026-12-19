"""Numerical infrastructure separating exact contractual Decimal arithmetic from analytical backends (Section 35)."""

from __future__ import annotations

from .array_backend import (
    DEFAULT_BACKEND_REGISTRY,
    HAS_NUMPY,
    NumPyArrayBackend,
    NumericalBackendRegistry,
    VectorArrayBackend,
)
from .clipping import clip_sequence, clip_value, negative_part, positive_part
from .conversion import coerce_numerical_pair, to_exact_decimal, to_float64
from .decimal_backend import DecimalBackend
from .float_backend import Float64Backend
from .non_finite import (
    handle_non_finite,
    is_finite_number,
    is_infinite_value,
    is_nan_value,
    mask_non_finite_sequence,
    validate_finite,
)
from .numerical_domains import (
    validate_non_negative_domain,
    validate_non_zero_domain,
    validate_positive_domain,
    validate_power_domain,
)
from .overflow import (
    DEFAULT_FLOAT_UNDERFLOW_THRESHOLD,
    check_magnitude_bounds,
    handle_overflow,
    handle_underflow,
)
from .policies import (
    ANALYTICAL_FLOAT64_POLICY,
    CONTRACTUAL_DECIMAL_POLICY,
    VECTOR_ARRAY_POLICY,
    NumericalPolicy,
)
from .precision import decimal_context, quantize_decimal
from .rounding import apply_numerical_rounding, round_decimal_explicit, round_float_explicit
from .safe_division import safe_divide
from .safe_logarithm import safe_ln, safe_log10, safe_log1p
from .safe_power import safe_exp, safe_power, safe_sqrt
from .stable_arithmetic import (
    stable_covariance,
    stable_expm1,
    stable_hypot,
    stable_logsumexp,
    stable_variance,
)
from .summation import exact_decimal_sum, neumaier_float_sum, stable_mean, stable_sum
from .tolerances import (
    NumericalTolerance,
    compare_contractual_exact,
    is_numerically_close,
)
from .types import (
    ComparisonContext,
    DivisionByZeroPolicy,
    MixedNumericalTypeError,
    MixedTypePolicy,
    NonFinitePolicy,
    NonFiniteValueError,
    NumericalBackendKind,
    NumericalBackendProtocol,
    NumericalDomainError,
    NumericalError,
    NumericalOverflowError,
    NumericalUnderflowError,
    OverflowPolicy,
    UnderflowPolicy,
)
from .validation import (
    NumericalValidationIssue,
    NumericalValidationReport,
    validate_numerical_policy,
    validate_numerical_sequence,
)

__all__ = (
    "NumericalBackendKind",
    "DivisionByZeroPolicy",
    "NonFinitePolicy",
    "OverflowPolicy",
    "UnderflowPolicy",
    "MixedTypePolicy",
    "ComparisonContext",
    "NumericalError",
    "NumericalDomainError",
    "NonFiniteValueError",
    "NumericalOverflowError",
    "NumericalUnderflowError",
    "MixedNumericalTypeError",
    "NumericalBackendProtocol",
    "NumericalPolicy",
    "CONTRACTUAL_DECIMAL_POLICY",
    "ANALYTICAL_FLOAT64_POLICY",
    "VECTOR_ARRAY_POLICY",
    "is_nan_value",
    "is_infinite_value",
    "is_finite_number",
    "validate_finite",
    "handle_non_finite",
    "mask_non_finite_sequence",
    "DEFAULT_FLOAT_UNDERFLOW_THRESHOLD",
    "handle_overflow",
    "handle_underflow",
    "check_magnitude_bounds",
    "validate_positive_domain",
    "validate_non_negative_domain",
    "validate_non_zero_domain",
    "validate_power_domain",
    "decimal_context",
    "quantize_decimal",
    "round_decimal_explicit",
    "round_float_explicit",
    "apply_numerical_rounding",
    "NumericalTolerance",
    "is_numerically_close",
    "compare_contractual_exact",
    "to_exact_decimal",
    "to_float64",
    "coerce_numerical_pair",
    "clip_value",
    "clip_sequence",
    "positive_part",
    "negative_part",
    "safe_divide",
    "safe_ln",
    "safe_log10",
    "safe_log1p",
    "safe_sqrt",
    "safe_power",
    "safe_exp",
    "exact_decimal_sum",
    "neumaier_float_sum",
    "stable_sum",
    "stable_mean",
    "stable_expm1",
    "stable_variance",
    "stable_covariance",
    "stable_logsumexp",
    "stable_hypot",
    "DecimalBackend",
    "Float64Backend",
    "HAS_NUMPY",
    "VectorArrayBackend",
    "NumPyArrayBackend",
    "NumericalBackendRegistry",
    "DEFAULT_BACKEND_REGISTRY",
    "NumericalValidationIssue",
    "NumericalValidationReport",
    "validate_numerical_policy",
    "validate_numerical_sequence",
)
