"""Mathematical domain validators for logarithm, square root, division, and power (Section 35.3)."""

from __future__ import annotations

from decimal import Decimal

from .non_finite import validate_finite
from .types import NumericalDomainError

__all__ = (
    "validate_positive_domain",
    "validate_non_negative_domain",
    "validate_non_zero_domain",
    "validate_power_domain",
)


def validate_positive_domain(value: Decimal | float | int, *, name: str = "value") -> Decimal | float | int:
    """Enforce strictly positive real domain ``x > 0`` (e.g. for ``ln(x)``)."""
    validate_finite(value, name=name)
    if value <= 0:
        raise NumericalDomainError(f"{name} must be strictly positive (got {value})")
    return value


def validate_non_negative_domain(value: Decimal | float | int, *, name: str = "value") -> Decimal | float | int:
    """Enforce non-negative real domain ``x >= 0`` (e.g. for ``sqrt(x)``)."""
    validate_finite(value, name=name)
    if value < 0:
        raise NumericalDomainError(f"{name} must be non-negative (got {value})")
    return value


def validate_non_zero_domain(value: Decimal | float | int, *, name: str = "denominator") -> Decimal | float | int:
    """Enforce non-zero domain ``x != 0`` (e.g. for division)."""
    validate_finite(value, name=name)
    if value == 0:
        raise NumericalDomainError(f"{name} cannot be zero")
    return value


def _is_integer_value(x: Decimal | float | int) -> bool:
    if isinstance(x, int) and not isinstance(x, bool):
        return True
    if isinstance(x, Decimal):
        return x == x.to_integral_value()
    if isinstance(x, float):
        return x.is_integer()
    return False


def validate_power_domain(
    base: Decimal | float | int,
    exponent: Decimal | float | int,
    *,
    name: str = "power",
) -> tuple[Decimal | float | int, Decimal | float | int]:
    """Validate real-valued domain for ``base ** exponent``."""
    validate_finite(base, name=f"{name}.base")
    validate_finite(exponent, name=f"{name}.exponent")
    if base == 0 and exponent <= 0:
        raise NumericalDomainError(f"{name}: 0 ** {exponent} is undefined in real arithmetic")
    if base < 0 and not _is_integer_value(exponent):
        raise NumericalDomainError(
            f"{name}: negative base ({base}) raised to non-integer exponent ({exponent}) is outside the real domain"
        )
    return base, exponent
