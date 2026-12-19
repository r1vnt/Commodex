"""Cancellation-resistant numerical algorithms (Welford variance/covariance, expm1, logsumexp, hypot) (Section 35.3)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from decimal import Decimal

from .conversion import to_exact_decimal, to_float64
from .non_finite import validate_finite
from .precision import decimal_context

__all__ = (
    "stable_expm1",
    "stable_variance",
    "stable_covariance",
    "stable_logsumexp",
    "stable_hypot",
)


def stable_expm1(value: Decimal | float | int, *, precision: int = 28) -> Decimal | float:
    """Cancellation-resistant ``exp(x) - 1`` accurate for very small ``|x|``."""
    validate_finite(value, name="stable_expm1.value")
    if isinstance(value, Decimal):
        with decimal_context(precision=precision + 10):
            res = value.exp() - Decimal("1")
        with decimal_context(precision=precision):
            return +res
    if isinstance(value, int) and not isinstance(value, bool):
        with decimal_context(precision=precision + 10):
            res = Decimal(value).exp() - Decimal("1")
        with decimal_context(precision=precision):
            return +res
    return math.expm1(float(value))


def stable_variance(
    values: Sequence[Decimal | float | int],
    *,
    ddof: int = 0,
) -> Decimal | float:
    """Welford's single-pass variance algorithm immune to catastrophic cancellation on large-mean prices."""
    n = len(values)
    if n == 0 or n - ddof <= 0:
        raise ValueError(f"Insufficient observations ({n}) for ddof={ddof}")
    use_float = any(isinstance(v, float) for v in values)

    if use_float:
        mean = 0.0
        m2 = 0.0
        for i, raw in enumerate(values, start=1):
            x = to_float64(raw, name=f"values[{i - 1}]")
            delta = x - mean
            mean += delta / i
            delta2 = x - mean
            m2 += delta * delta2
        return m2 / float(n - ddof)

    mean_d = Decimal("0")
    m2_d = Decimal("0")
    for i, raw in enumerate(values, start=1):
        x_d = to_exact_decimal(raw, name=f"values[{i - 1}]")
        delta_d = x_d - mean_d
        mean_d += delta_d / Decimal(i)
        delta2_d = x_d - mean_d
        m2_d += delta_d * delta2_d
    return m2_d / Decimal(n - ddof)


def stable_covariance(
    xs: Sequence[Decimal | float | int],
    ys: Sequence[Decimal | float | int],
    *,
    ddof: int = 0,
) -> Decimal | float:
    """Numerically stable online Welford covariance between two aligned series."""
    n = len(xs)
    if n != len(ys):
        raise ValueError(f"xs length ({n}) must match ys length ({len(ys)})")
    if n == 0 or n - ddof <= 0:
        raise ValueError(f"Insufficient paired observations ({n}) for ddof={ddof}")

    use_float = any(isinstance(v, float) for v in xs) or any(isinstance(v, float) for v in ys)
    if use_float:
        mx = 0.0
        my = 0.0
        c = 0.0
        for i, (rx, ry) in enumerate(zip(xs, ys, strict=True), start=1):
            x = to_float64(rx)
            y = to_float64(ry)
            dx = x - mx
            mx += dx / i
            dy = y - my
            my += dy / i
            c += dx * (y - my)
        return c / float(n - ddof)

    mx_d = Decimal("0")
    my_d = Decimal("0")
    c_d = Decimal("0")
    for i, (rx, ry) in enumerate(zip(xs, ys, strict=True), start=1):
        x_d = to_exact_decimal(rx)
        y_d = to_exact_decimal(ry)
        dx_d = x_d - mx_d
        mx_d += dx_d / Decimal(i)
        dy_d = y_d - my_d
        my_d += dy_d / Decimal(i)
        c_d += dx_d * (y_d - my_d)
    return c_d / Decimal(n - ddof)


def stable_logsumexp(values: Sequence[float | int | Decimal]) -> float:
    """Overflow-safe ``ln(sum(exp(x_i)))`` via max-shift trick."""
    if not values:
        raise ValueError("Cannot compute stable_logsumexp on an empty sequence")
    fs = [to_float64(v, name=f"values[{i}]") for i, v in enumerate(values)]
    m = max(fs)
    s = math.fsum(math.exp(x - m) for x in fs)
    return m + math.log(s)


def stable_hypot(a: float | int | Decimal, b: float | int | Decimal) -> float:
    """Overflow-resistant Euclidean norm ``sqrt(a^2 + b^2)``."""
    return math.hypot(to_float64(a, name="a"), to_float64(b, name="b"))
