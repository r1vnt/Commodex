"""Quantity grids are anchored at the minimum order size."""

from ....core.conventions.quantity import MinimumQuantityRule, validate_trade_quantity


def validate_quantity_increment(quantity, increment, *, minimum=1, unit="contracts"):
    validate_trade_quantity(quantity, MinimumQuantityRule(minimum, unit, increment))
