"""Controlled numerical type conversions preventing silent float/Decimal mixing (Section 35.3)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .non_finite import validate_finite
from .types import MixedNumericalTypeError, MixedTypePolicy

__all__ = (
    "to_exact_decimal",
    "to_float64",
    "coerce_numerical_pair",
)


def to_exact_decimal(
    value: Any,
    *,
    allow_float: bool = False,
    name: str = "value",
) -> Decimal:
    """Convert ``value`` to finite ``Decimal``; rejects raw ``float`` unless ``allow_float=True``."""
    if isinstance(value, bool):
        raise TypeError(f"{name} cannot be a bool")
    if isinstance(value, Decimal):
        validate_finite(value, name=name)
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, str):
        dec = Decimal(value.strip())
        validate_finite(dec, name=name)
        return dec
    if isinstance(value, float):
        if not allow_float:
            raise MixedNumericalTypeError(
                f"Implicit float -> Decimal conversion for {name} is prohibited; pass allow_float=True explicitly"
            )
        validate_finite(value, name=name)
        return Decimal(str(value))
    raise TypeError(f"Unsupported type for Decimal conversion ({name}): {type(value).__name__}")


def to_float64(value: Any, *, name: str = "value") -> float:
    """Convert a finite numeric scalar to IEEE 754 ``float``."""
    if isinstance(value, bool):
        raise TypeError(f"{name} cannot be a bool")
    if not isinstance(value, (Decimal, float, int)):
        raise TypeError(f"Unsupported type for float64 conversion ({name}): {type(value).__name__}")
    validate_finite(value, name=name)
    out = float(value)
    validate_finite(out, name=name)
    return out


def coerce_numerical_pair(
    a: Decimal | float | int,
    b: Decimal | float | int,
    *,
    policy: MixedTypePolicy = MixedTypePolicy.STRICT_REJECT,
) -> tuple[Decimal, Decimal] | tuple[float, float]:
    """Coerce a pair of numeric scalars under an explicit :class:`MixedTypePolicy`."""
    if isinstance(a, bool) or isinstance(b, bool):
        raise TypeError("Boolean values are not valid numeric operands")
    is_a_dec = isinstance(a, Decimal)
    is_b_dec = isinstance(b, Decimal)
    is_a_flt = isinstance(a, float)
    is_b_flt = isinstance(b, float)

    # Pure Decimal (or Decimal + int)
    if (is_a_dec or isinstance(a, int)) and (is_b_dec or isinstance(b, int)):
        return (to_exact_decimal(a, name="a"), to_exact_decimal(b, name="b"))

    # Pure float (or float + int)
    if (is_a_flt or isinstance(a, int)) and (is_b_flt or isinstance(b, int)):
        return (to_float64(a, name="a"), to_float64(b, name="b"))

    # Mixed Decimal and float
    if policy is MixedTypePolicy.STRICT_REJECT:
        raise MixedNumericalTypeError(
            f"Cannot mix {type(a).__name__} and {type(b).__name__} under MixedTypePolicy.STRICT_REJECT"
        )
    if policy is MixedTypePolicy.PROMOTE_TO_DECIMAL:
        return (to_exact_decimal(a, allow_float=True, name="a"), to_exact_decimal(b, allow_float=True, name="b"))
    return (to_float64(a, name="a"), to_float64(b, name="b"))
