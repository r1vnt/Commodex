"""Shared instrument quantity checks."""

from decimal import Decimal

from ..identifiers import _text


def number(value, name, *, minimum=None):
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be Decimal or int")
    result = Decimal(value)
    if not result.is_finite() or minimum is not None and result < minimum:
        raise ValueError(f"Invalid {name}")
    return result


def positive(value, name):
    result = number(value, name)
    if result <= 0:
        raise ValueError(f"{name} must be positive")
    return result


def unit_name(value):
    from ....core.units.registry import parse_unit

    value = _text(value, "unit")
    parse_unit(value)
    return value


def validate_quantity_specification(spec):
    from .types import QuantitySpecification

    if not isinstance(spec, QuantitySpecification):
        raise TypeError("Expected QuantitySpecification")
    spec.validate()
