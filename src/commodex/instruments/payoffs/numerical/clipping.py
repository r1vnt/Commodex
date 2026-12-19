"""Domain-safe scalar and sequence clipping and positive/negative part helpers (Section 35.1)."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import TypeVar

from .non_finite import validate_finite

__all__ = (
    "clip_value",
    "clip_sequence",
    "positive_part",
    "negative_part",
)

TNum = TypeVar("TNum", Decimal, float, int)


def clip_value(
    value: TNum,
    *,
    lower: TNum | None = None,
    upper: TNum | None = None,
) -> TNum:
    """Clamp ``value`` into ``[lower, upper]`` after validating finiteness and bound ordering."""
    validate_finite(value, name="value")
    if lower is not None:
        validate_finite(lower, name="lower")
    if upper is not None:
        validate_finite(upper, name="upper")
    if lower is not None and upper is not None and lower > upper:
        raise ValueError(f"clip lower bound ({lower}) cannot exceed upper bound ({upper})")
    out = value
    if lower is not None and out < lower:
        out = lower
    if upper is not None and out > upper:
        out = upper
    return out


def clip_sequence(
    values: Sequence[TNum],
    *,
    lower: TNum | None = None,
    upper: TNum | None = None,
) -> tuple[TNum, ...]:
    """Clamp every element of ``values`` into ``[lower, upper]``."""
    return tuple(clip_value(v, lower=lower, upper=upper) for v in values)


def positive_part(value: TNum) -> TNum:
    """Compute ``max(value, 0)`` preserving exact numeric type."""
    validate_finite(value, name="value")
    zero: Any = Decimal("0") if isinstance(value, Decimal) else (0.0 if isinstance(value, float) else 0)
    return value if value > zero else zero


def negative_part(value: TNum) -> TNum:
    """Compute ``max(-value, 0)`` preserving exact numeric type."""
    validate_finite(value, name="value")
    zero: Any = Decimal("0") if isinstance(value, Decimal) else (0.0 if isinstance(value, float) else 0)
    return -value if value < zero else zero
