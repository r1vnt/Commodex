"""Static instrument capabilities. The enclosing product supplies the quotation."""

from dataclasses import dataclass

from .block_trades import BlockTradeSpecification
from .clearing import ClearingSpecification
from .eligibility import OrderPermission
from .enums import TradingMode
from .order_types import OrderType
from .position_limits import PositionLimitReference
from .price_limits import PriceBoundsSpecification, price_increment, validate_price_context
from .sessions import TradingSessionReference
from .time_in_force import TimeInForce
from .trade_size import TradeSizeSpecification, TradingSizeRule, validate_size
from .trading_status import TradingStatus
from .validation import validate_trading_specification
from .venue import TradingVenue


@dataclass(frozen=True, slots=True, kw_only=True)
class TradingSpecification:
    venue: TradingVenue
    matching_mechanism: TradingMode
    session: TradingSessionReference | None = None
    permissions: tuple[OrderPermission, ...] = ()
    trade_size: TradingSizeRule | None = None
    block_trades: BlockTradeSpecification | None = None
    price_limits: PriceBoundsSpecification | None = None
    position_limits: tuple[PositionLimitReference, ...] = ()
    clearing: ClearingSpecification | None = None
    status: TradingStatus = TradingStatus.ACTIVE

    def __post_init__(self):
        object.__setattr__(self, "matching_mechanism", TradingMode(self.matching_mechanism))
        object.__setattr__(self, "status", TradingStatus(self.status))
        object.__setattr__(self, "permissions", tuple(self.permissions))
        object.__setattr__(self, "position_limits", tuple(self.position_limits))
        self.validate()

    def validate(self) -> None:
        validate_trading_specification(self)

    @property
    def order_types(self) -> tuple[OrderType, ...]:
        return tuple(p.order_type for p in self.permissions)

    def supports(self, order_type: OrderType, time_in_force: TimeInForce) -> bool:
        """Declared capability, independent of suspension or session hours."""
        kind, duration = OrderType(order_type), TimeInForce(time_in_force)
        return any(p.order_type == kind and duration in p.time_in_force for p in self.permissions)

    def is_tradeable(self, *, closing_only=False) -> bool:
        return self.status.permits_trading(closing_only=closing_only)

    def validate_trade_size(self, size, *, block=False, **context):
        """Check the venue size rule in its own units, independently of product quantities."""
        if self.trade_size is None:
            raise ValueError("No venue size rule specified")
        if block:
            if self.block_trades is not None:
                if not self.block_trades.eligible:
                    raise ValueError("Block trades are ineligible")
            elif not isinstance(self.trade_size, TradeSizeSpecification) or self.trade_size.minimum_block is None:
                raise ValueError("Block eligibility unspecified")
        validate_size(size, self.trade_size, block=block, **context)
        if block and self.block_trades and self.block_trades.minimum is not None:
            if size < self.block_trades.minimum:
                raise ValueError("Below minimum block size")

    def get_price_increment(self, quotation, price=None, *, context=None):
        return price_increment(quotation, price, context=context)

    def validate_price(self, price, quotation, *, context=None, reference_price=None):
        validate_price_context(context)
        quotation.validate(price, context=context, reference_price=reference_price)
        if self.price_limits is not None:
            self.price_limits.validate(price, context=context, reference_price=reference_price)
