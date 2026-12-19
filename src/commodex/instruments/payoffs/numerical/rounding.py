"""Explicit contractual and analytical rounding utilities reusing Core Conventions ``RoundingMode`` (Section 35.3)."""

from __future__ import annotations

from decimal import Decimal

from ....core.conventions.enums import RoundingMode
from ..primitives.rounding import round_value
from .non_finite import validate_finite
from .precision import quantize_decimal

__all__ = (
    "round_decimal_explicit",
    "round_float_explicit",
    "apply_numerical_rounding",
)


def round_decimal_explicit(
    value: Decimal,
    *,
    decimals: int,
    rounding_mode: RoundingMode = RoundingMode.HALF_EVEN,
) -> Decimal:
    """Round a ``Decimal`` using explicit Core Conventions ``RoundingMode``."""
    validate_finite(value, name="value")
    return quantize_decimal(value, decimals=decimals, rounding_mode=rounding_mode)


def round_float_explicit(
    value: float,
    *,
    decimals: int,
    rounding_mode: RoundingMode = RoundingMode.HALF_EVEN,
) -> float:
    """Round a finite float via exact ``Decimal(str(value))`` under explicit ``RoundingMode``."""
    validate_finite(value, name="value")
    dec = Decimal(str(value))
    return float(round_value(dec, decimals=decimals, rounding_mode=rounding_mode).value)


def apply_numerical_rounding(
    value: Decimal | float | int,
    *,
    decimals: int,
    rounding_mode: RoundingMode = RoundingMode.HALF_EVEN,
) -> Decimal | float:
    """Round either ``Decimal`` or ``float`` under an explicit rounding policy."""
    if isinstance(value, Decimal):
        return round_decimal_explicit(value, decimals=decimals, rounding_mode=rounding_mode)
    if isinstance(value, int) and not isinstance(value, bool):
        return round_decimal_explicit(Decimal(value), decimals=decimals, rounding_mode=rounding_mode)
    if isinstance(value, float):
        return round_float_explicit(value, decimals=decimals, rounding_mode=rounding_mode)
    raise TypeError(f"Unsupported value type for rounding: {type(value).__name__}")
