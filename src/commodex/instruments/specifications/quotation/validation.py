"""Shared exact input checks for quotation definitions."""

from decimal import Decimal

from ....core.conventions.quotation import TickSizeRule


def decimal(value, name="price"):
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
        raise TypeError(f"{name} must be Decimal or int")
    result = Decimal(value)
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


def positive(value, name):
    value = decimal(value, name)
    if value <= 0:
        raise ValueError(f"{name} must be positive")
    return value


def increment(value):
    return TickSizeRule(value).tick_size


def validate_quotation(specification, price, *, context=None, reference_price=None):
    """Check the executable grid and applicable price limits independently."""
    from .tick_size import is_valid_tick_price
    from .types import QuotationSpecification

    if not isinstance(specification, QuotationSpecification):
        raise TypeError("Expected QuotationSpecification")
    if not is_valid_tick_price(price, specification.tick_size, context=context):
        raise ValueError("Off-grid quotation")
    if specification.bounds is not None:
        specification.bounds.validate(price, context=context, reference_price=reference_price)
