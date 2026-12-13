"""All 20 canonical lifecycle date queries (Section 23.1)."""

from __future__ import annotations

from dataclasses import dataclass

from ..enums import LifecycleEventStatus, LifecycleEventType
from ..types import TemporalPoint
from .events import (
    LifecycleEventSource,
    event_reference_point,
    get_earliest_event,
    get_latest_event,
)

__all__ = (
    "DateQueryResult",
    "get_event_date_info",
    "get_listing_date",
    "get_first_trade_date",
    "get_last_trade_date",
    "get_first_notice_date",
    "get_last_notice_date",
    "get_first_position_date",
    "get_last_position_date",
    "get_first_holding_date",
    "get_last_holding_date",
    "get_expiry_date",
    "get_maturity_date",
    "get_prompt_date",
    "get_first_delivery_date",
    "get_last_delivery_date",
    "get_first_fixing_date",
    "get_last_fixing_date",
    "get_final_settlement_date",
    "get_cash_settlement_date",
    "get_payment_due_date",
    "get_completion_date",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class DateQueryResult:
    """Resolved lifecycle milestone date paired with explicit event status and provenance."""

    event_type: LifecycleEventType
    value: TemporalPoint | None
    status: LifecycleEventStatus | None
    event_id: str | None = None
    calendar_id: str | None = None


def get_event_date_info(
    source: LifecycleEventSource,
    event_type: LifecycleEventType | str,
    *,
    prefer_occurred: bool = True,
    prefer_latest: bool = False,
) -> DateQueryResult:
    """Resolve date and explicit event status for ``event_type``."""
    et = LifecycleEventType(event_type)
    ev = (
        get_latest_event(source, event_type=et, prefer_occurred=prefer_occurred)
        if prefer_latest
        else get_earliest_event(source, event_type=et, prefer_occurred=prefer_occurred)
    )
    if ev is None:
        return DateQueryResult(event_type=et, value=None, status=None)
    try:
        st: LifecycleEventStatus | None = LifecycleEventStatus(ev.status)
    except ValueError:
        st = None
    return DateQueryResult(
        event_type=et,
        value=event_reference_point(ev, prefer_occurred=prefer_occurred),
        status=st,
        event_id=str(ev.event_id),
        calendar_id=ev.calendar_id,
    )


def _query_date(
    source: LifecycleEventSource,
    event_type: LifecycleEventType,
    *,
    prefer_occurred: bool = True,
    prefer_latest: bool = False,
) -> TemporalPoint | None:
    return get_event_date_info(
        source,
        event_type,
        prefer_occurred=prefer_occurred,
        prefer_latest=prefer_latest,
    ).value


def get_listing_date(source: LifecycleEventSource) -> TemporalPoint | None:
    return _query_date(source, LifecycleEventType.LISTING)


def get_first_trade_date(source: LifecycleEventSource) -> TemporalPoint | None:
    return _query_date(source, LifecycleEventType.FIRST_TRADE)


def get_last_trade_date(source: LifecycleEventSource) -> TemporalPoint | None:
    return _query_date(source, LifecycleEventType.LAST_TRADE, prefer_latest=True)


def get_first_notice_date(source: LifecycleEventSource) -> TemporalPoint | None:
    return _query_date(source, LifecycleEventType.FIRST_NOTICE)


def get_last_notice_date(source: LifecycleEventSource) -> TemporalPoint | None:
    return _query_date(source, LifecycleEventType.LAST_NOTICE, prefer_latest=True)


def get_first_position_date(source: LifecycleEventSource) -> TemporalPoint | None:
    return _query_date(source, LifecycleEventType.FIRST_POSITION)


def get_last_position_date(source: LifecycleEventSource) -> TemporalPoint | None:
    return _query_date(source, LifecycleEventType.LAST_POSITION, prefer_latest=True)


def get_first_holding_date(source: LifecycleEventSource) -> TemporalPoint | None:
    return _query_date(source, LifecycleEventType.FIRST_HOLDING)


def get_last_holding_date(source: LifecycleEventSource) -> TemporalPoint | None:
    return _query_date(source, LifecycleEventType.LAST_HOLDING, prefer_latest=True)


def get_expiry_date(source: LifecycleEventSource) -> TemporalPoint | None:
    return _query_date(source, LifecycleEventType.EXPIRY, prefer_latest=True)


def get_maturity_date(source: LifecycleEventSource) -> TemporalPoint | None:
    return _query_date(source, LifecycleEventType.MATURITY, prefer_latest=True)


def get_prompt_date(source: LifecycleEventSource) -> TemporalPoint | None:
    return _query_date(source, LifecycleEventType.PROMPT_DATE, prefer_latest=True)


def get_first_delivery_date(source: LifecycleEventSource) -> TemporalPoint | None:
    return _query_date(source, LifecycleEventType.FIRST_DELIVERY) or _query_date(
        source, LifecycleEventType.DELIVERY_START
    )


def get_last_delivery_date(source: LifecycleEventSource) -> TemporalPoint | None:
    return _query_date(source, LifecycleEventType.LAST_DELIVERY, prefer_latest=True) or _query_date(
        source, LifecycleEventType.DELIVERY_END, prefer_latest=True
    )


def get_first_fixing_date(source: LifecycleEventSource) -> TemporalPoint | None:
    return _query_date(source, LifecycleEventType.FIRST_FIXING) or _query_date(
        source, LifecycleEventType.FIXING
    )


def get_last_fixing_date(source: LifecycleEventSource) -> TemporalPoint | None:
    return _query_date(source, LifecycleEventType.LAST_FIXING, prefer_latest=True) or _query_date(
        source, LifecycleEventType.FIXING, prefer_latest=True
    )


def get_final_settlement_date(source: LifecycleEventSource) -> TemporalPoint | None:
    return _query_date(source, LifecycleEventType.FINAL_SETTLEMENT, prefer_latest=True)


def get_cash_settlement_date(source: LifecycleEventSource) -> TemporalPoint | None:
    return _query_date(source, LifecycleEventType.CASH_SETTLEMENT, prefer_latest=True)


def get_payment_due_date(source: LifecycleEventSource) -> TemporalPoint | None:
    return _query_date(source, LifecycleEventType.PAYMENT_DUE, prefer_latest=True)


def get_completion_date(source: LifecycleEventSource) -> TemporalPoint | None:
    return _query_date(source, LifecycleEventType.COMPLETION, prefer_latest=True) or _query_date(
        source, LifecycleEventType.DISCHARGE, prefer_latest=True
    )
