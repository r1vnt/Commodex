"""Explicit overflow detection and documented underflow handling (Section 35.3)."""

from __future__ import annotations

import math
from decimal import Decimal
from typing import Any

from .non_finite import is_infinite_value
from .types import (
    NumericalOverflowError,
    NumericalUnderflowError,
    OverflowPolicy,
    UnderflowPolicy,
)

__all__ = (
    "DEFAULT_FLOAT_UNDERFLOW_THRESHOLD",
    "handle_overflow",
    "handle_underflow",
    "check_magnitude_bounds",
)

DEFAULT_FLOAT_UNDERFLOW_THRESHOLD = 1e-300


def handle_overflow(
    value: Decimal | float | int,
    *,
    max_magnitude: Decimal | float | None = None,
    policy: OverflowPolicy = OverflowPolicy.RAISE,
    name: str = "value",
) -> Decimal | float | int:
    """Detect infinite or bound-exceeding overflow and apply :class:`OverflowPolicy`."""
    is_inf = is_infinite_value(value)
    exceeded = False
    if not is_inf and max_magnitude is not None:
        if isinstance(value, Decimal):
            limit = max_magnitude if isinstance(max_magnitude, Decimal) else Decimal(str(max_magnitude))
            exceeded = abs(value) > limit
        else:
            exceeded = abs(float(value)) > float(max_magnitude)

    if not is_inf and not exceeded:
        return value

    if policy is OverflowPolicy.RAISE:
        raise NumericalOverflowError(f"{name} overflowed (value={value}, max_magnitude={max_magnitude})")
    if policy is OverflowPolicy.RETURN_INFINITY:
        sign = -1 if value < 0 else 1
        if isinstance(value, Decimal):
            return Decimal("-Infinity") if sign < 0 else Decimal("Infinity")
        return -math.inf if sign < 0 else math.inf

    # CLIP
    if max_magnitude is None:
        raise NumericalOverflowError(f"{name} overflowed to infinity with no max_magnitude for CLIP")
    sign = -1 if value < 0 else 1
    if isinstance(value, Decimal):
        limit = max_magnitude if isinstance(max_magnitude, Decimal) else Decimal(str(max_magnitude))
        return -limit if sign < 0 else limit
    limit_f = float(max_magnitude)
    return -limit_f if sign < 0 else limit_f


def handle_underflow(
    value: Decimal | float | int,
    *,
    threshold: Decimal | float | None = None,
    policy: UnderflowPolicy = UnderflowPolicy.PRESERVE_SUBNORMAL,
    name: str = "value",
) -> Decimal | float | int:
    """Detect non-zero sub-threshold underflow and apply :class:`UnderflowPolicy`."""
    if value == 0:
        return value
    is_under = False
    if isinstance(value, Decimal):
        if threshold is not None:
            thr = threshold if isinstance(threshold, Decimal) else Decimal(str(threshold))
            is_under = Decimal("0") < abs(value) < thr
    else:
        thr_f = float(threshold) if threshold is not None else DEFAULT_FLOAT_UNDERFLOW_THRESHOLD
        is_under = 0.0 < abs(float(value)) < thr_f

    if not is_under:
        return value

    if policy is UnderflowPolicy.PRESERVE_SUBNORMAL:
        return value
    if policy is UnderflowPolicy.FLUSH_TO_ZERO:
        return Decimal("0") if isinstance(value, Decimal) else 0.0
    raise NumericalUnderflowError(f"{name} underflowed below threshold ({value})")


def check_magnitude_bounds(
    value: Decimal | float | int,
    *,
    max_magnitude: Decimal | float | None = None,
    underflow_threshold: Decimal | float | None = None,
    overflow_policy: OverflowPolicy = OverflowPolicy.RAISE,
    underflow_policy: UnderflowPolicy = UnderflowPolicy.PRESERVE_SUBNORMAL,
    name: str = "value",
) -> Decimal | float | int:
    """Apply both overflow and underflow checks sequentially."""
    v = handle_overflow(value, max_magnitude=max_magnitude, policy=overflow_policy, name=name)
    return handle_underflow(v, threshold=underflow_threshold, policy=underflow_policy, name=name)
