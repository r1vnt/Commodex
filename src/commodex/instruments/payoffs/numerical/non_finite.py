"""NaN and Infinity detection, rejection, and analytical masking utilities (Section 35.3)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from .types import NonFinitePolicy, NonFiniteValueError

__all__ = (
    "is_nan_value",
    "is_infinite_value",
    "is_finite_number",
    "validate_finite",
    "handle_non_finite",
    "mask_non_finite_sequence",
)


def is_nan_value(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, Decimal):
        return value.is_nan()
    if isinstance(value, float):
        return math.isnan(value)
    return False


def is_infinite_value(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, Decimal):
        return value.is_infinite()
    if isinstance(value, float):
        return math.isinf(value)
    return False


def is_finite_number(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, Decimal):
        return value.is_finite()
    if isinstance(value, int):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    return False


def validate_finite(value: Any, *, name: str = "value", allow_infinity: bool = False) -> Any:
    """Validate that ``value`` is neither NaN nor (unless permitted) Infinity."""
    if is_nan_value(value):
        raise NonFiniteValueError(f"{name} cannot be NaN")
    if is_infinite_value(value) and not allow_infinity:
        raise NonFiniteValueError(f"{name} cannot be infinite ({value})")
    if not isinstance(value, (Decimal, float, int)) or isinstance(value, bool):
        raise TypeError(f"{name} must be a numeric scalar (got {type(value).__name__})")
    return value


def handle_non_finite(
    value: Any,
    *,
    policy: NonFinitePolicy = NonFinitePolicy.REJECT,
    name: str = "value",
) -> Any:
    """Apply explicit :class:`NonFinitePolicy` to a numeric scalar."""
    if is_finite_number(value):
        return value
    if is_nan_value(value):
        if policy is NonFinitePolicy.MASK_NONE:
            return None
        raise NonFiniteValueError(f"{name} is NaN (rejected under policy={policy.value})")
    if is_infinite_value(value):
        if policy is NonFinitePolicy.ALLOW_INFINITY:
            return value
        if policy is NonFinitePolicy.MASK_NONE:
            return None
        raise NonFiniteValueError(f"{name} is infinite ({value}; rejected under policy={policy.value})")
    raise TypeError(f"{name} must be a numeric scalar (got {type(value).__name__})")


def mask_non_finite_sequence(
    values: Sequence[Any],
    *,
    policy: NonFinitePolicy = NonFinitePolicy.MASK_NONE,
) -> tuple[Any, ...]:
    """Process a sequence of values under ``policy``, masking NaN/Inf to ``None`` in analytical mode."""
    return tuple(handle_non_finite(v, policy=policy, name=f"values[{i}]") for i, v in enumerate(values))
