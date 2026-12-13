"""Apply an externally reported instrument halt to trading permissions."""

from dataclasses import dataclass

from ..trading.opening import TradingTransitionResult
from ..trading.suspension import suspend_trading
from ..trading.trading_status import TradingLifecycleRecord, TradingLifecycleStatus as Status


@dataclass(frozen=True, slots=True)
class TradingHalt:
    previous: TradingLifecycleRecord
    suspension: TradingTransitionResult


def record_trading_halt(record: TradingLifecycleRecord, *, suspended_at, reason, source_id):
    if record.status not in (Status.OPEN, Status.CLOSE_ONLY):
        raise ValueError("Only active trading can be halted")
    transition = suspend_trading(
        record, suspended_at=suspended_at, reason=reason, source_id=source_id,
    )
    return TradingHalt(record, transition)
