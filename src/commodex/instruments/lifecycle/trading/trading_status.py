"""Trading lifecycle status, granular position permissions, and broker close-out separation (Section 7)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import InstrumentId, SpecificationVersion, _text
from ..types import LifecycleMetadata, TemporalPoint, _opt_text, _temporal_point

__all__ = (
    "TradingLifecycleStatus",
    "BrokerCloseOutDeadline",
    "TradingPermissions",
    "TradingLifecycleRecord",
    "evaluate_trading_permissions",
    "can_open_position",
    "can_increase_position",
    "can_reduce_position",
    "can_close_position",
    "can_trade",
)


class TradingLifecycleStatus(StrEnum):
    """Operational trading state of an instrument (independent of post-trading settlement/delivery)."""

    PRE_TRADING = "pre_trading"
    OPEN = "open"
    CLOSE_ONLY = "close_only"
    SUSPENDED = "suspended"
    CLOSED = "closed"
    TERMINATED = "terminated"


@dataclass(frozen=True, slots=True)
class BrokerCloseOutDeadline:
    """Broker-specific position close-out cutoff — strictly distinct from official exchange expiry/LTD."""

    broker_id: str
    deadline_at: TemporalPoint
    enforces_close_only_from: TemporalPoint | None = None
    reason: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "broker_id", _text(self.broker_id, "broker_id"))
        dl = _temporal_point(self.deadline_at, "deadline_at")
        if dl is None:
            raise ValueError("deadline_at is required on BrokerCloseOutDeadline")
        object.__setattr__(self, "deadline_at", dl)
        object.__setattr__(
            self,
            "enforces_close_only_from",
            _temporal_point(self.enforces_close_only_from, "enforces_close_only_from"),
        )
        if not isinstance(self.reason, str):
            raise TypeError("reason must be a string")


@dataclass(frozen=True, slots=True)
class TradingPermissions:
    """Granular trading permission matrix for opening, increasing, reducing, and closing positions."""

    can_open: bool
    can_increase: bool
    can_reduce: bool
    can_close: bool
    can_trade: bool
    effective_status: TradingLifecycleStatus
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class TradingLifecycleRecord:
    """Immutable trading lifecycle state for an instrument.

    Preserves official exchange trading, holding, and position dates separately
    from broker-imposed close-out deadlines, and tracks whether post-trading
    obligations (delivery, exercise, payment) remain outstanding after trading
    terminates.
    """

    instrument_id: InstrumentId
    status: TradingLifecycleStatus = TradingLifecycleStatus.PRE_TRADING
    first_trade_at: TemporalPoint | None = None
    last_trade_at: TemporalPoint | None = None
    holding_start: date | None = None
    holding_end: date | None = None
    position_start: date | None = None
    position_end: date | None = None
    close_only_from: TemporalPoint | None = None
    terminated_at: TemporalPoint | None = None
    broker_close_out_deadlines: tuple[BrokerCloseOutDeadline, ...] = ()
    has_outstanding_obligations: bool = False
    calendar_id: str | None = None
    specification_version: SpecificationVersion | None = None
    metadata: LifecycleMetadata | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "status", TradingLifecycleStatus(self.status))
        for attr in ("first_trade_at", "last_trade_at", "close_only_from", "terminated_at"):
            object.__setattr__(self, attr, _temporal_point(getattr(self, attr), attr))
        for attr in ("holding_start", "holding_end", "position_start", "position_end"):
            val = getattr(self, attr)
            if val is not None and type(val) is not date:
                raise TypeError(f"{attr} must be an exact civil date")
        bds = tuple(self.broker_close_out_deadlines)
        if any(not isinstance(b, BrokerCloseOutDeadline) for b in bds):
            raise TypeError("broker_close_out_deadlines must contain BrokerCloseOutDeadline instances")
        object.__setattr__(self, "broker_close_out_deadlines", bds)
        if type(self.has_outstanding_obligations) is not bool:
            raise TypeError("has_outstanding_obligations must be a bool")
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        if self.specification_version is not None:
            object.__setattr__(self, "specification_version", SpecificationVersion(self.specification_version))
        if self.metadata is not None and not isinstance(self.metadata, LifecycleMetadata):
            raise TypeError("metadata must be a LifecycleMetadata or None")

    def get_broker_deadline(self, broker_id: str) -> BrokerCloseOutDeadline | None:
        target = _text(broker_id, "broker_id")
        for item in self.broker_close_out_deadlines:
            if item.broker_id == target:
                return item
        return None


def _compare_point(left: TemporalPoint, right: TemporalPoint) -> int:
    if type(left) is date and type(right) is date:
        return -1 if left < right else (1 if left > right else 0)
    if isinstance(left, UTCTimestamp) and isinstance(right, UTCTimestamp):
        return -1 if left < right else (1 if left > right else 0)
    ld = left if type(left) is date else left.value.date()
    rd = right if type(right) is date else right.value.date()
    return -1 if ld < rd else (1 if ld > rd else 0)


def evaluate_trading_permissions(
    record: TradingLifecycleRecord,
    *,
    as_of: date | datetime | UTCTimestamp | None = None,
    broker_id: str | None = None,
) -> TradingPermissions:
    """Evaluate granular position permissions for ``record`` at ``as_of`` (optionally applying broker close-out rules)."""
    if not isinstance(record, TradingLifecycleRecord):
        raise TypeError("record must be a TradingLifecycleRecord")
    now = _temporal_point(as_of, "as_of") if as_of is not None else None
    reasons: list[str] = []
    status = record.status

    if status in {
        TradingLifecycleStatus.PRE_TRADING,
        TradingLifecycleStatus.SUSPENDED,
        TradingLifecycleStatus.CLOSED,
        TradingLifecycleStatus.TERMINATED,
    }:
        reasons.append(f"Trading status is {status.value!r}")
        return TradingPermissions(False, False, False, False, False, status, tuple(reasons))

    if now is not None:
        if record.first_trade_at is not None and _compare_point(now, record.first_trade_at) < 0:
            reasons.append(f"Reference time {now} precedes official first_trade_at {record.first_trade_at}")
            return TradingPermissions(False, False, False, False, False, TradingLifecycleStatus.PRE_TRADING, tuple(reasons))
        if record.terminated_at is not None and _compare_point(now, record.terminated_at) >= 0:
            reasons.append(f"Reference time {now} is at/after terminated_at {record.terminated_at}")
            return TradingPermissions(False, False, False, False, False, TradingLifecycleStatus.TERMINATED, tuple(reasons))
        if record.last_trade_at is not None and _compare_point(now, record.last_trade_at) > 0:
            reasons.append(f"Reference time {now} is past official last_trade_at {record.last_trade_at}")
            return TradingPermissions(False, False, False, False, False, TradingLifecycleStatus.TERMINATED, tuple(reasons))

        # Apply broker-specific close-out restrictions ONLY when querying for that broker
        if broker_id is not None:
            broker_dl = record.get_broker_deadline(broker_id)
            if broker_dl is not None:
                if _compare_point(now, broker_dl.deadline_at) > 0:
                    reasons.append(
                        f"Broker {broker_id!r} close-out deadline ({broker_dl.deadline_at}) passed "
                        "(official exchange trading may remain open)"
                    )
                    return TradingPermissions(False, False, False, False, False, TradingLifecycleStatus.CLOSED, tuple(reasons))
                if broker_dl.enforces_close_only_from is not None and _compare_point(now, broker_dl.enforces_close_only_from) >= 0:
                    reasons.append(f"Broker {broker_id!r} close-only period active since {broker_dl.enforces_close_only_from}")
                    status = TradingLifecycleStatus.CLOSE_ONLY

        if record.close_only_from is not None and _compare_point(now, record.close_only_from) >= 0:
            reasons.append(f"Exchange close-only restriction active since {record.close_only_from}")
            status = TradingLifecycleStatus.CLOSE_ONLY

    if status is TradingLifecycleStatus.CLOSE_ONLY:
        if not reasons:
            reasons.append("Instrument is in close-only mode; opening or increasing exposure is prohibited")
        return TradingPermissions(
            can_open=False,
            can_increase=False,
            can_reduce=True,
            can_close=True,
            can_trade=True,
            effective_status=TradingLifecycleStatus.CLOSE_ONLY,
            reasons=tuple(reasons),
        )

    return TradingPermissions(
        can_open=True,
        can_increase=True,
        can_reduce=True,
        can_close=True,
        can_trade=True,
        effective_status=TradingLifecycleStatus.OPEN,
        reasons=(),
    )


def can_open_position(
    record: TradingLifecycleRecord,
    *,
    as_of: date | datetime | UTCTimestamp | None = None,
    broker_id: str | None = None,
) -> bool:
    return evaluate_trading_permissions(record, as_of=as_of, broker_id=broker_id).can_open


def can_increase_position(
    record: TradingLifecycleRecord,
    *,
    as_of: date | datetime | UTCTimestamp | None = None,
    broker_id: str | None = None,
) -> bool:
    return evaluate_trading_permissions(record, as_of=as_of, broker_id=broker_id).can_increase


def can_reduce_position(
    record: TradingLifecycleRecord,
    *,
    as_of: date | datetime | UTCTimestamp | None = None,
    broker_id: str | None = None,
) -> bool:
    return evaluate_trading_permissions(record, as_of=as_of, broker_id=broker_id).can_reduce


def can_close_position(
    record: TradingLifecycleRecord,
    *,
    as_of: date | datetime | UTCTimestamp | None = None,
    broker_id: str | None = None,
) -> bool:
    return evaluate_trading_permissions(record, as_of=as_of, broker_id=broker_id).can_close


def can_trade(
    record: TradingLifecycleRecord,
    *,
    as_of: date | datetime | UTCTimestamp | None = None,
    broker_id: str | None = None,
) -> bool:
    return evaluate_trading_permissions(record, as_of=as_of, broker_id=broker_id).can_trade
