"""Numerically stable summation (Neumaier-Kahan compensated float sum & exact Decimal sum) (Section 35.3)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from decimal import Decimal

from .conversion import to_exact_decimal, to_float64
from .non_finite import validate_finite

__all__ = (
    "exact_decimal_sum",
    "neumaier_float_sum",
    "stable_sum",
    "stable_mean",
)


def exact_decimal_sum(values: Sequence[Decimal | int]) -> Decimal:
    """Exact arbitrary-precision Decimal sum preserving every significant digit."""
    total = Decimal("0")
    for idx, v in enumerate(values):
        total += to_exact_decimal(v, name=f"values[{idx}]")
    return total


def neumaier_float_sum(values: Sequence[float | int | Decimal]) -> float:
    """Kahan-Babuška-Neumaier compensated summation resisting floating-point absorption & cancellation."""
    total = 0.0
    comp = 0.0
    for idx, raw in enumerate(values):
        x = to_float64(raw, name=f"values[{idx}]")
        t = total + x
        if abs(total) >= abs(x):
            comp += (total - t) + x
        else:
            comp += (x - t) + total
        total = t
    out = total + comp
    validate_finite(out, name="neumaier_float_sum")
    return out


def stable_sum(values: Sequence[Decimal | float | int]) -> Decimal | float:
    """Dispatch to exact Decimal summation for Decimal/int inputs or Neumaier compensated sum for floats."""
    if not values:
        return Decimal("0")
    if any(isinstance(v, float) for v in values):
        return neumaier_float_sum(values)
    return exact_decimal_sum(values)  # type: ignore[arg-type]


def stable_mean(
    values: Sequence[Decimal | float | int],
    *,
    weights: Sequence[Decimal | float | int] | None = None,
) -> Decimal | float:
    """Compute a numerically stable arithmetic or weighted mean."""
    if not values:
        raise ValueError("Cannot compute stable_mean on an empty sequence")
    if weights is None:
        s = stable_sum(values)
        return s / Decimal(len(values)) if isinstance(s, Decimal) else s / float(len(values))

    if len(weights) != len(values):
        raise ValueError(f"weights length ({len(weights)}) must match values length ({len(values)})")
    use_float = any(isinstance(v, float) for v in values) or any(isinstance(w, float) for w in weights)
    if use_float:
        ws = [to_float64(w, name=f"weights[{i}]") for i, w in enumerate(weights)]
        if any(w < 0.0 for w in ws):
            raise ValueError("weights must be >= 0")
        w_sum = neumaier_float_sum(ws)
        if w_sum <= 0.0 or not math.isfinite(w_sum):
            raise ValueError("Total weight must be finite and strictly positive")
        num = neumaier_float_sum([to_float64(v) * w for v, w in zip(values, ws, strict=True)])
        return num / w_sum

    ws_d = [to_exact_decimal(w, name=f"weights[{i}]") for i, w in enumerate(weights)]
    if any(w < Decimal("0") for w in ws_d):
        raise ValueError("weights must be >= 0")
    w_sum_d = exact_decimal_sum(ws_d)
    if w_sum_d <= Decimal("0"):
        raise ValueError("Total weight must be strictly positive")
    num_d = exact_decimal_sum([to_exact_decimal(v) * w for v, w in zip(values, ws_d, strict=True)])
    return num_d / w_sum_d
