"""Core numerical backend enumerations, policies, exceptions, and protocols (Section 35)."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from enum import StrEnum
from typing import Any, Protocol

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
)

NumericScalar = Decimal | float | int


class NumericalBackendKind(StrEnum):
    """Supported numerical execution backends (Section 35.2)."""

    DECIMAL = "decimal"
    FLOAT64 = "float64"
    NUMPY = "numpy"
    VECTOR_PYTHON = "vector_python"
    ACCELERATED = "accelerated"
    CUSTOM = "custom"


class DivisionByZeroPolicy(StrEnum):
    """Explicit treatment for zero denominators (Section 35.3)."""

    RAISE = "raise"
    RETURN_ZERO = "return_zero"
    RETURN_NONE = "return_none"
    RETURN_NAN = "return_nan"


class NonFinitePolicy(StrEnum):
    """Explicit treatment for NaN and Infinity values (Section 35.3)."""

    REJECT = "reject"
    MASK_NONE = "mask_none"
    ALLOW_INFINITY = "allow_infinity"


class OverflowPolicy(StrEnum):
    """Explicit treatment for numerical overflow (Section 35.3)."""

    RAISE = "raise"
    CLIP = "clip"
    RETURN_INFINITY = "return_infinity"


class UnderflowPolicy(StrEnum):
    """Documented treatment for numerical underflow (Section 35.3)."""

    FLUSH_TO_ZERO = "flush_to_zero"
    PRESERVE_SUBNORMAL = "preserve_subnormal"
    RAISE = "raise"


class MixedTypePolicy(StrEnum):
    """Controlled conversion policy for mixed numerical types (Section 35.3)."""

    STRICT_REJECT = "strict_reject"
    PROMOTE_TO_DECIMAL = "promote_to_decimal"
    PROMOTE_TO_FLOAT64 = "promote_to_float64"


class ComparisonContext(StrEnum):
    """Separates exact contractual comparisons from analytical approximation checks (Section 35.3)."""

    CONTRACTUAL_EXACT = "contractual_exact"
    ANALYTICAL_APPROXIMATION = "analytical_approximation"


class NumericalError(ValueError):
    """Base error for numerical domain, overflow, underflow, or non-finite violations."""


class NumericalDomainError(NumericalError):
    """Raised when an input lies outside the mathematical domain (e.g. ln(<=0), sqrt(<0), x/0)."""


class NonFiniteValueError(NumericalError):
    """Raised when NaN or Infinity is encountered under a rejecting policy."""


class NumericalOverflowError(NumericalError):
    """Raised on arithmetic overflow under OverflowPolicy.RAISE."""


class NumericalUnderflowError(NumericalError):
    """Raised on arithmetic underflow under UnderflowPolicy.RAISE."""


class MixedNumericalTypeError(TypeError):
    """Raised when incompatible numeric types (e.g. Decimal and float) are mixed under STRICT_REJECT."""


class NumericalBackendProtocol(Protocol):
    """Uniform protocol implemented by Decimal, Float64, Array/NumPy, and custom numerical backends."""

    @property
    def kind(self) -> NumericalBackendKind: ...
    def add(self, a: Any, b: Any) -> Any: ...
    def sub(self, a: Any, b: Any) -> Any: ...
    def mul(self, a: Any, b: Any) -> Any: ...
    def div(self, a: Any, b: Any) -> Any: ...
    def neg(self, a: Any) -> Any: ...
    def abs(self, a: Any) -> Any: ...
    def sqrt(self, a: Any) -> Any: ...
    def log(self, a: Any) -> Any: ...
    def exp(self, a: Any) -> Any: ...
    def pow(self, base: Any, exponent: Any) -> Any: ...
    def maximum(self, a: Any, b: Any) -> Any: ...
    def minimum(self, a: Any, b: Any) -> Any: ...
    def positive_part(self, a: Any) -> Any: ...
    def clip(self, a: Any, lower: Any = None, upper: Any = None) -> Any: ...
    def sum(self, values: Sequence[Any]) -> Any: ...
