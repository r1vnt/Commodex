"""Contract and lot constraints use Quantity. Physical sizes use a Core unit rule."""

from ....core.conventions.quantity import MinimumQuantityRule, validate_trade_quantity
from ..quantity.trade_size import TradeSizeSpecification
from ..quantity.validation import unit_name

TradingSizeRule = TradeSizeSpecification | MinimumQuantityRule


def validate_size_rule(rule: TradingSizeRule):
    if isinstance(rule, MinimumQuantityRule):
        unit_name(rule.quantity_unit)
    elif not isinstance(rule, TradeSizeSpecification):
        raise TypeError("Expected TradeSizeSpecification or MinimumQuantityRule")


def validate_size(size, rule: TradingSizeRule, *, block=False, spread=False,
                  lots_per_contract=1, market_id=None):
    if isinstance(rule, MinimumQuantityRule):
        validate_trade_quantity(size, rule)
    else:
        rule.validate(size, block=block, spread=spread,
                      lots_per_contract=lots_per_contract, market_id=market_id)
