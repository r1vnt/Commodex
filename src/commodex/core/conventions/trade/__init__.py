"""Trade conventions package — directions, sign conventions, execution, fees, and allocation."""

from __future__ import annotations

from .allocation import AllocationConvention, AllocationSplit
from .direction import (
    CANONICAL_DIRECTION_CONVENTION,
    DirectionConvention,
    consideration_cash_flow_from_trade,
    invert_trade_direction,
    physical_from_trade,
    position_from_trade,
)
from .enums import (
    AllocationMethod,
    AllocationPriceBasis,
    AllocationRemainderPolicy,
    CashFlowDirection,
    ExecutionMethod,
    FeeBasis,
    FeeCategory,
    PhysicalDirection,
    PositionDirection,
    QuantitySignMode,
    TradeDateRollPolicy,
    TradeDirection,
    TradeRole,
    TransactionType,
)
from .execution import ExecutionConvention
from .fees import TradeFeeRule, TradeFeeScheduleConvention
from .quantity_sign import QuantitySignConvention
from .trade_date import TradeAttribution, TradeDateConvention
from .transaction_type import (
    TransactionTypeConvention,
    default_transaction_type_convention,
)
from .types import TradeContext, TradeConvention, TradeReference
from .validation import (
    TradeValidationError,
    ensure_valid_trade_convention,
    validate_trade_convention,
)

__all__ = [
    "AllocationConvention",
    "AllocationMethod",
    "AllocationPriceBasis",
    "AllocationRemainderPolicy",
    "AllocationSplit",
    "CANONICAL_DIRECTION_CONVENTION",
    "CashFlowDirection",
    "DirectionConvention",
    "ExecutionConvention",
    "ExecutionMethod",
    "FeeBasis",
    "FeeCategory",
    "PhysicalDirection",
    "PositionDirection",
    "QuantitySignConvention",
    "QuantitySignMode",
    "TradeAttribution",
    "TradeContext",
    "TradeConvention",
    "TradeDateConvention",
    "TradeDateRollPolicy",
    "TradeDirection",
    "TradeFeeRule",
    "TradeFeeScheduleConvention",
    "TradeReference",
    "TradeRole",
    "TradeValidationError",
    "TransactionType",
    "TransactionTypeConvention",
    "consideration_cash_flow_from_trade",
    "default_transaction_type_convention",
    "ensure_valid_trade_convention",
    "invert_trade_direction",
    "physical_from_trade",
    "position_from_trade",
    "validate_trade_convention",
]
