"""Intraday and final variation settlement lifecycle tracking (Section 14.3)."""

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

__all__ = (
    "record_intraday_variation",
    "record_final_variation",
)


def record_intraday_variation(
    state: SettlementState,
    *,
    record_id: SettlementRecordId | str,
    reference_date: date,
    calculation_at: datetime | UTCTimestamp,
    due_at: date | datetime | UTCTimestamp,
    obligations: Iterable[SettlementObligation] = (),
    settlement_result: SettlementResult | None = None,
    price_reference: SettlementPriceReference | None = None,
    source_id: str = "clearing_house",
    evidence_reference: str | None = None,
) -> SettlementActionResult:
    """Record an intraday variation margin settlement event."""
    if not isinstance(state, SettlementState):
        raise TypeError("state must be a SettlementState")
    rid = SettlementRecordId(record_id)
    if state.get_record(rid) is not None:
        raise ValueError(f"Duplicate settlement record_id {str(rid)!r}")

    dates = SettlementDateSchedule(
        settlement_reference_date=reference_date,
        settlement_calculation_date=calculation_at,
        settlement_due_date=due_at,
    )
    record = SettlementLifecycleRecord(
        record_id=rid,
        instrument_id=state.instrument_id,
        event_kind=SettlementLifecycleEventKind.INTRADAY_VARIATION_SETTLEMENT,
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
    )
    obs = ObservedEvent(
        event_id=f"EVT:INTRADAY_VAR:{rid}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.DAILY_SETTLEMENT,
        status=LifecycleEventStatus.OCCURRED,
        occurred_at=dates.settlement_calculation_date or reference_date,
        source_id=record.source_id,
        evidence_reference=evidence_reference,
        payload={
            "settlement_event_kind": SettlementLifecycleEventKind.INTRADAY_VARIATION_SETTLEMENT.value,
            "record_id": str(rid),
            "obligation_ids": tuple(item.obligation_id for item in record.obligations),
            "obligation_count": len(record.obligations),
        },
    )
    return SettlementActionResult(state=new_state, event=obs.to_lifecycle_event(), record=record)


def record_final_variation(
    state: SettlementState,
    *,
    record_id: SettlementRecordId | str,
    reference_date: date,
    calculation_date: date | datetime | UTCTimestamp,
    due_date: date | datetime | UTCTimestamp,
    final_settlement_date: date | datetime | UTCTimestamp | None = None,
    obligations: Iterable[SettlementObligation] = (),
    settlement_result: SettlementResult | None = None,
    price_reference: SettlementPriceReference | None = None,
    source_id: str = "clearing_house",
    evidence_reference: str | None = None,
) -> SettlementActionResult:
    """Record final variation settlement against the last settled reference price."""
    if not isinstance(state, SettlementState):
        raise TypeError("state must be a SettlementState")
    rid = SettlementRecordId(record_id)
    if state.get_record(rid) is not None:
        raise ValueError(f"Duplicate settlement record_id {str(rid)!r}")

    dates = SettlementDateSchedule(
        settlement_reference_date=reference_date,
        settlement_price_publication_date=price_reference.published_at
        if price_reference is not None
        else None,
        settlement_calculation_date=calculation_date,
        settlement_due_date=due_date,
        final_settlement_date=final_settlement_date,
    )
    record = SettlementLifecycleRecord(
        record_id=rid,
        instrument_id=state.instrument_id,
        event_kind=SettlementLifecycleEventKind.FINAL_VARIATION_SETTLEMENT,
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
    )
    obs = ObservedEvent(
        event_id=f"EVT:FINAL_VAR:{rid}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.FINAL_SETTLEMENT,
        status=LifecycleEventStatus.OCCURRED,
        occurred_at=dates.settlement_calculation_date or reference_date,
        source_id=record.source_id,
        evidence_reference=evidence_reference,
        payload={
            "settlement_event_kind": SettlementLifecycleEventKind.FINAL_VARIATION_SETTLEMENT.value,
            "record_id": str(rid),
            "obligation_ids": tuple(item.obligation_id for item in record.obligations),
            "obligation_count": len(record.obligations),
        },
    )
    return SettlementActionResult(state=new_state, event=obs.to_lifecycle_event(), record=record)
