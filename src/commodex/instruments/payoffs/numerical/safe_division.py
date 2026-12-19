"""Domain-checked safe division respecting explicit zero-denominator and mixed-type policies (Section 35.3)."""

from __future__ import annotations

import math
from decimal import Decimal

from .conversion import coerce_numerical_pair
from .non_finite import validate_finite
from .overflow import check_magnitude_bounds
from .precision import decimal_context
from .types import (
    DivisionByZeroPolicy,
    MixedTypePolicy,
    NumericalDomainError,
    OverflowPolicy,
    UnderflowPolicy,
)

__all__ = ("safe_divide",)


def safe_divide(
    numerator: Decimal | float | int,
    denominator: Decimal | float | int,
    *,
    zero_policy: DivisionByZeroPolicy = DivisionByZeroPolicy.RAISE,
    mixed_policy: MixedTypePolicy = MixedTypePolicy.STRICT_REJECT,
    allow_negative_denominator: bool = True,
    precision: int = 28,
    overflow_policy: OverflowPolicy = OverflowPolicy.RAISE,
    underflow_policy: UnderflowPolicy = UnderflowPolicy.PRESERVE_SUBNORMAL,
) -> Decimal | float | None:
    """Divide ``numerator / denominator`` with explicit zero-denominator and sign-domain rules."""
    a, b = coerce_numerical_pair(numerator, denominator, policy=mixed_policy)
    validate_finite(a, name="numerator")
    validate_finite(b, name="denominator")

    if not allow_negative_denominator and b < 0:
        raise NumericalDomainError(f"Negative denominator ({b}) prohibited when allow_negative_denominator=False")

    if b == 0:
        if zero_policy is DivisionByZeroPolicy.RAISE:
            raise NumericalDomainError("Division by zero")
        if zero_policy is DivisionByZeroPolicy.RETURN_ZERO:
            return Decimal("0") if isinstance(a, Decimal) else 0.0
        if zero_policy is DivisionByZeroPolicy.RETURN_NONE:
            return None
        # RETURN_NAN
        return Decimal("NaN") if isinstance(a, Decimal) else math.nan

    if isinstance(a, Decimal):
        assert isinstance(b, Decimal)
        with decimal_context(precision=precision):
            res = a / b
    else:
        res = float(a) / float(b)

    return check_magnitude_bounds(
        res,
        overflow_policy=overflow_policy,
        underflow_policy=underflow_policy,
        name="safe_divide",
    )  # type: ignore[return-value]
