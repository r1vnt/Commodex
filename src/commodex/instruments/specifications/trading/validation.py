"""Cross-check venue restrictions without evaluating position compliance."""

from .block_trades import BlockTradeSpecification
from .clearing import ClearingSpecification
from .eligibility import OrderPermission
from .position_limits import PositionLimitReference
from .price_limits import PriceBoundsSpecification
from .sessions import TradingSessionReference
from .trade_size import MinimumQuantityRule, TradeSizeSpecification, validate_size_rule
from .venue import TradingVenue


def validate_trading_specification(spec) -> None:
    if not isinstance(spec.venue, TradingVenue):
        raise TypeError("Expected TradingVenue")
    for value, kind in (
        (spec.session, TradingSessionReference), (spec.price_limits, PriceBoundsSpecification),
        (spec.block_trades, BlockTradeSpecification), (spec.clearing, ClearingSpecification),
    ):
        if value is not None and not isinstance(value, kind):
            raise TypeError(f"Expected {kind.__name__}")
    if not all(isinstance(p, OrderPermission) for p in spec.permissions):
        raise TypeError("Expected OrderPermission entries")
    if len(set(spec.order_types)) != len(spec.permissions):
        raise ValueError("Duplicate permission for order type")
    if not all(isinstance(p, PositionLimitReference) for p in spec.position_limits):
        raise TypeError("Expected PositionLimitReference entries")
    if len(set(spec.position_limits)) != len(spec.position_limits):
        raise ValueError("Duplicate position rule")
    size = spec.trade_size
    if size is not None:
        validate_size_rule(size)
    block = spec.block_trades
    if block is None:
        return
    if isinstance(size, TradeSizeSpecification) and size.minimum_block is not None:
        if not block.eligible or block.minimum not in (None, size.minimum_block):
            raise ValueError("Conflicting block rules")
    if block.minimum is not None:
        if size is None:
            raise ValueError("Block threshold requires a trading size basis")
        maximum = size.maximum_trade_quantity if isinstance(size, MinimumQuantityRule) else size.maximum
        if maximum is not None and block.minimum > maximum:
            raise ValueError("Block threshold exceeds maximum trade size")
