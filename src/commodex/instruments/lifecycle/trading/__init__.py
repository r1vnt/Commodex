"""Public API for Commodex instrument trading lifecycle (Section 7)."""

from .close_only import add_broker_close_out_deadline, enter_close_only_mode
from .closure import close_trading, terminate_trading
from .first_trade import apply_first_trade, schedule_first_trade_event
from .holding_periods import HoldingPeriod, apply_holding_period
from .last_trade import apply_last_trade, schedule_last_trade_event
from .opening import TradingTransitionResult, open_trading
from .position_dates import PositionDateWindow, apply_position_dates
from .resumption import resume_trading
from .suspension import suspend_trading
from .trading_status import (
    BrokerCloseOutDeadline,
    TradingLifecycleRecord,
    TradingLifecycleStatus,
    TradingPermissions,
    can_close_position,
    can_increase_position,
    can_open_position,
    can_reduce_position,
    can_trade,
    evaluate_trading_permissions,
)
from .validation import (
    TradingValidationIssue,
    TradingValidationResult,
    validate_trading_lifecycle,
)

__all__ = (
    # Status & granular permissions
    "TradingLifecycleStatus",
    "BrokerCloseOutDeadline",
    "TradingPermissions",
    "TradingLifecycleRecord",
    "TradingTransitionResult",
    "evaluate_trading_permissions",
    "can_open_position",
    "can_increase_position",
    "can_reduce_position",
    "can_close_position",
    "can_trade",
    # Trading lifecycle transitions & milestones (Section 7.1)
    "schedule_first_trade_event",
    "apply_first_trade",
    "schedule_last_trade_event",
    "apply_last_trade",
    "open_trading",
    "close_trading",
    "terminate_trading",
    "suspend_trading",
    "resume_trading",
    "enter_close_only_mode",
    "add_broker_close_out_deadline",
    "HoldingPeriod",
    "apply_holding_period",
    "PositionDateWindow",
    "apply_position_dates",
    # Validation
    "TradingValidationIssue",
    "TradingValidationResult",
    "validate_trading_lifecycle",
)
