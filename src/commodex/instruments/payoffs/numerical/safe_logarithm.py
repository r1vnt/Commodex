"""Domain-checked natural, base-10, and stable log1p logarithms (Section 35.3)."""

from __future__ import annotations

import math
from decimal import Decimal

from .numerical_domains import validate_positive_domain
from .precision import decimal_context

__all__ = (
    "safe_ln",
    "safe_log10",
    "safe_log1p",
)


def safe_ln(value: Decimal | float | int, *, precision: int = 28) -> Decimal | float:
    """Natural logarithm ``ln(x)`` rejecting non-positive inputs with :class:`NumericalDomainError`."""
    validate_positive_domain(value, name="safe_ln.value")
    if isinstance(value, Decimal):
        with decimal_context(precision=precision):
            return value.ln()
    if isinstance(value, int) and not isinstance(value, bool):
        with decimal_context(precision=precision):
            return Decimal(value).ln()
    return math.log(float(value))


def safe_log10(value: Decimal | float | int, *, precision: int = 28) -> Decimal | float:
    """Base-10 logarithm ``log10(x)`` rejecting non-positive inputs."""
    validate_positive_domain(value, name="safe_log10.value")
    if isinstance(value, Decimal):
        with decimal_context(precision=precision):
            return value.log10()
    if isinstance(value, int) and not isinstance(value, bool):
        with decimal_context(precision=precision):
            return Decimal(value).log10()
    return math.log10(float(value))


def safe_log1p(value: Decimal | float | int, *, precision: int = 28) -> Decimal | float:
    """Cancellation-resistant ``ln(1 + x)`` rejecting ``x <= -1``."""
    if isinstance(value, Decimal):
        validate_positive_domain(Decimal("1") + value, name="1 + x")
        with decimal_context(precision=precision + 8):
            res = (Decimal("1") + value).ln()
        with decimal_context(precision=precision):
            return +res
    if isinstance(value, int) and not isinstance(value, bool):
        validate_positive_domain(1 + value, name="1 + x")
        with decimal_context(precision=precision):
            return Decimal(1 + value).ln()
    validate_positive_domain(1.0 + float(value), name="1 + x")
    return math.log1p(float(value))
