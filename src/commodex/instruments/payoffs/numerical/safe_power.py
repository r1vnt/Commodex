"""Domain-checked square root, power, and exponential with overflow detection (Section 35.3)."""

from __future__ import annotations

import math
from decimal import Decimal, Overflow as DecimalOverflow

from .conversion import coerce_numerical_pair
from .non_finite import validate_finite
from .numerical_domains import validate_non_negative_domain, validate_power_domain
from .overflow import check_magnitude_bounds
from .precision import decimal_context
from .types import (
    MixedTypePolicy,
    NumericalOverflowError,
    OverflowPolicy,
    UnderflowPolicy,
)

__all__ = (
    "safe_sqrt",
    "safe_power",
    "safe_exp",
)


def safe_sqrt(value: Decimal | float | int, *, precision: int = 28) -> Decimal | float:
    """Real square root ``sqrt(x)`` rejecting negative inputs with :class:`NumericalDomainError`."""
    validate_non_negative_domain(value, name="safe_sqrt.value")
    if isinstance(value, Decimal):
        with decimal_context(precision=precision):
            return value.sqrt()
    if isinstance(value, int) and not isinstance(value, bool):
        with decimal_context(precision=precision):
            return Decimal(value).sqrt()
    return math.sqrt(float(value))


def safe_power(
    base: Decimal | float | int,
    exponent: Decimal | float | int,
    *,
    mixed_policy: MixedTypePolicy = MixedTypePolicy.STRICT_REJECT,
    precision: int = 28,
    overflow_policy: OverflowPolicy = OverflowPolicy.RAISE,
    underflow_policy: UnderflowPolicy = UnderflowPolicy.PRESERVE_SUBNORMAL,
) -> Decimal | float:
    """Real power ``base ** exponent`` rejecting out-of-domain inputs and detecting overflow."""
    b, e = coerce_numerical_pair(base, exponent, policy=mixed_policy)
    validate_power_domain(b, e, name="safe_power")
    try:
        if isinstance(b, Decimal):
            assert isinstance(e, Decimal)
            with decimal_context(precision=precision):
                if b < Decimal("0"):
                    res = b ** int(e)
                else:
                    res = b ** e
        else:
            res = math.pow(float(b), float(e))
    except (OverflowError, DecimalOverflow) as exc:
        if overflow_policy is OverflowPolicy.RAISE:
            raise NumericalOverflowError(f"safe_power({b}, {e}) overflowed") from exc
        inf_val = Decimal("Infinity") if isinstance(b, Decimal) else math.inf
        return check_magnitude_bounds(inf_val, overflow_policy=overflow_policy, name="safe_power")  # type: ignore[return-value]

    return check_magnitude_bounds(
        res,
        overflow_policy=overflow_policy,
        underflow_policy=underflow_policy,
        name="safe_power",
    )  # type: ignore[return-value]


def safe_exp(
    value: Decimal | float | int,
    *,
    precision: int = 28,
    overflow_policy: OverflowPolicy = OverflowPolicy.RAISE,
    underflow_policy: UnderflowPolicy = UnderflowPolicy.PRESERVE_SUBNORMAL,
) -> Decimal | float:
    """Real exponential ``exp(x)`` with explicit overflow/underflow handling."""
    validate_finite(value, name="safe_exp.value")
    try:
        if isinstance(value, Decimal):
            with decimal_context(precision=precision):
                res: Decimal | float = value.exp()
        elif isinstance(value, int) and not isinstance(value, bool):
            with decimal_context(precision=precision):
                res = Decimal(value).exp()
        else:
            res = math.exp(float(value))
    except (OverflowError, DecimalOverflow) as exc:
        if overflow_policy is OverflowPolicy.RAISE:
            raise NumericalOverflowError(f"safe_exp({value}) overflowed") from exc
        inf_val = Decimal("Infinity") if isinstance(value, Decimal) else math.inf
        return check_magnitude_bounds(inf_val, overflow_policy=overflow_policy, name="safe_exp")  # type: ignore[return-value]

    return check_magnitude_bounds(
        res,
        overflow_policy=overflow_policy,
        underflow_policy=underflow_policy,
        name="safe_exp",
    )  # type: ignore[return-value]
