"""Daily variation settlement lifecycle tracking (Section 14.3)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.types import ObservedEvent
from .types import (
    SettlementActionResult,
    SettlementDateSchedule,
    SettlementLifecycleEventKind,
    SettlementLifecycleRecord,
    SettlementLifecycleStatus,
    SettlementMethod,
    SettlementObligation,
    SettlementPriceReference,
    SettlementRecordId,
    SettlementResult,
    SettlementState,
)

__all__ = ("record_daily_settlement",)


def record_daily_settlement(
    state: SettlementState,
    *,
    record_id: SettlementRecordId | str,
    reference_date: date,
    calculation_date: date | datetime | UTCTimestamp,
    due_date: date | datetime | UTCTimestamp,
    obligations: Iterable[SettlementObligation] = (),
    settlement_result: SettlementResult | None = None,
    price_reference: SettlementPriceReference | None = None,
    price_publication_date: date | datetime | UTCTimestamp | None = None,
    cash_payment_date: date | datetime | UTCTimestamp | None = None,
    source_id: str = "clearing_house",
    evidence_reference: str | None = None,
) -> SettlementActionResult:
    """Record a daily mark-to-market variation settlement cycle and its Core-computed obligations."""
    if not isinstance(state, SettlementState):
        raise TypeError("state must be a SettlementState")
    rid = SettlementRecordId(record_id)
    if state.get_record(rid) is not None:
        raise ValueError(f"Duplicate settlement record_id {str(rid)!r}")

    dates = SettlementDateSchedule(
        settlement_reference_date=reference_date,
        settlement_price_publication_date=price_publication_date
        or (price_reference.published_at if price_reference is not None else None),
        settlement_calculation_date=calculation_date,
        settlement_due_date=due_date,
        cash_payment_date=cash_payment_date,
    )
    record = SettlementLifecycleRecord(
        record_id=rid,
        instrument_id=state.instrument_id,
        event_kind=SettlementLifecycleEventKind.DAILY_VARIATION_SETTLEMENT,
        method=SettlementMethod.CASH,
        status=SettlementLifecycleStatus.CALCULATED,
        dates=dates,
        obligations=tuple(obligations),
        settlement_result=settlement_result,
        price_reference=price_reference or state.latest_price,
        source_id=source_id,
        evidence_reference=evidence_reference,
    )

    new_state = replace(
        state,
        status=SettlementLifecycleStatus.CALCULATED,
        dates=state.dates.merge_from(dates),
        records=(*state.records, record),
        latest_price=price_reference or state.latest_price,
    )
    obs = ObservedEvent(
        event_id=f"EVT:DAILY_SETT:{rid}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.DAILY_SETTLEMENT,
        status=LifecycleEventStatus.OCCURRED,
        occurred_at=dates.settlement_calculation_date or reference_date,
        source_id=record.source_id,
        evidence_reference=evidence_reference,
        payload={
            "settlement_event_kind": SettlementLifecycleEventKind.DAILY_VARIATION_SETTLEMENT.value,
            "record_id": str(rid),
            "obligation_ids": tuple(item.obligation_id for item in record.obligations),
            "obligation_count": len(record.obligations),
            "settlement_reference_date": reference_date.isoformat(),
        },
    )
    return SettlementActionResult(state=new_state, event=obs.to_lifecycle_event(), record=record)
