"""Enumerations for trade direction, execution, fees, attribution, and allocation conventions."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

__all__ = [
    "AllocationMethod",
    "AllocationPriceBasis",
    "AllocationRemainderPolicy",
    "CashFlowDirection",
    "ExecutionMethod",
    "FeeBasis",
    "FeeCategory",
    "PhysicalDirection",
    "PositionDirection",
    "QuantitySignMode",
    "TradeDateRollPolicy",
    "TradeDirection",
    "TradeRole",
    "TransactionType",
]


class TradeDirection(StrEnum):
    """Execution side of a trade."""

    BUY = "buy"
    SELL = "sell"

    @property
    def sign(self) -> Literal[1, -1]:
        """Canonical sign: ``+1`` for BUY, ``-1`` for SELL."""
        return 1 if self is TradeDirection.BUY else -1


class PositionDirection(StrEnum):
    """Directional exposure of an open commodity or derivative position."""

    LONG = "long"
    SHORT = "short"
    FLAT = "flat"

    @property
    def sign(self) -> Literal[1, -1, 0]:
        """Canonical sign: ``+1`` for LONG, ``-1`` for SHORT, ``0`` for FLAT."""
        if self is PositionDirection.LONG:
            return 1
        if self is PositionDirection.SHORT:
            return -1
        return 0


class CashFlowDirection(StrEnum):
    """Monetary cash-flow direction from the book/entity perspective."""

    RECEIVE = "receive"
    PAY = "pay"

    @property
    def sign(self) -> Literal[1, -1]:
        """Canonical sign: ``+1`` for RECEIVE (inflow), ``-1`` for PAY (outflow)."""
        return 1 if self is CashFlowDirection.RECEIVE else -1


class PhysicalDirection(StrEnum):
    """Physical commodity movement direction from the book/entity perspective."""

    TAKE_DELIVERY = "take_delivery"
    DELIVER = "deliver"

    @property
    def sign(self) -> Literal[1, -1]:
        """Canonical sign: ``+1`` for TAKE_DELIVERY (inflow), ``-1`` for DELIVER (outflow)."""
        return 1 if self is PhysicalDirection.TAKE_DELIVERY else -1


class TransactionType(StrEnum):
    """Commercial transaction classification."""

    SPOT = "spot"
    FORWARD = "forward"
    FUTURE = "future"
    SWAP = "swap"
    OPTION = "option"
    SPREAD = "spread"
    PHYSICAL_SUPPLY = "physical_supply"
    EFRP = "efrp"
    CUSTOM = "custom"


class ExecutionMethod(StrEnum):
    """Venue or market execution mechanism."""

    EXCHANGE = "exchange"
    OTC = "otc"
    AUCTION = "auction"
    TENDER = "tender"
    VOICE_BROKER = "voice_broker"
    ELECTRONIC_PLATFORM = "electronic_platform"
    BLOCK_TRADE = "block_trade"
    BILATERAL = "bilateral"
    CUSTOM = "custom"


class QuantitySignMode(StrEnum):
    """How trade quantities encode directionality."""

    SIGNED = "signed"
    UNSIGNED_WITH_DIRECTION = "unsigned_with_direction"


class FeeBasis(StrEnum):
    """Calculation basis for a trade or execution fee."""

    PER_LOT = "per_lot"
    PER_UNIT = "per_unit"
    FIXED = "fixed"
    PERCENTAGE_OF_NOTIONAL = "percentage_of_notional"
    CUSTOM = "custom"


class FeeCategory(StrEnum):
    """Commercial classification of trade-related fees."""

    EXCHANGE = "exchange"
    CLEARING = "clearing"
    BROKERAGE = "brokerage"
    EXECUTION = "execution"
    REGULATORY = "regulatory"
    GIVE_UP = "give_up"
    LOGISTICS = "logistics"
    OTHER = "other"


class TradeDateRollPolicy(StrEnum):
    """Rule mapping execution timestamps to contractual trade dates."""

    EXACT_EXECUTION_DATE = "exact_execution_date"
    NEXT_TRADING_SESSION_AFTER_CUTOFF = "next_trading_session_after_cutoff"
    VENUE_BUSINESS_DATE = "venue_business_date"
    MANUAL_OVERRIDE = "manual_override"


class AllocationMethod(StrEnum):
    """Methodology for splitting a parent block trade into child allocations."""

    PRO_RATA = "pro_rata"
    EXACT_QUANTITY = "exact_quantity"
    PERCENTAGE = "percentage"
    AVERAGE_PRICE = "average_price"
    FILL_MATCHED = "fill_matched"
    CUSTOM = "custom"


class AllocationPriceBasis(StrEnum):
    """Price assignment rule for child trades allocated from a parent trade."""

    WEIGHTED_AVERAGE_PRICE = "weighted_average_price"
    EXACT_FILL_PRICE = "exact_fill_price"
    CONTRACTUAL_PRICE = "contractual_price"


class AllocationRemainderPolicy(StrEnum):
    """How rounding remainders are assigned when allocating a parent trade."""

    LAST_CHILD = "last_child"
    LARGEST_CHILD = "largest_child"
    REJECT_REMAINDER = "reject_remainder"
    PARENT_RETAINS = "parent_retains"


class TradeRole(StrEnum):
    """Capacity in which an entity executes or books a trade."""

    PRINCIPAL = "principal"
    AGENT = "agent"
    BROKER = "broker"
    EXECUTING_BROKER = "executing_broker"
    CLEARING_BROKER = "clearing_broker"
    GIVE_UP_COUNTERPARTY = "give_up_counterparty"
