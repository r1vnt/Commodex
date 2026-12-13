"""Final contractual settlement lifecycle tracking independently of interim variation (Section 14.2)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace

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
    SettlementQuantityReference,
    SettlementRecordId,
    SettlementResult,
    SettlementState,
)

__all__ = ("record_final_settlement",)


def record_final_settlement(
    state: SettlementState,
    *,
    record_id: SettlementRecordId | str,
    dates: SettlementDateSchedule,
    source_id: str,
    method: SettlementMethod | str | None = None,
    event_kind: SettlementLifecycleEventKind | str | None = None,
    obligations: Iterable[SettlementObligation] = (),
    settlement_result: SettlementResult | None = None,
    price_reference: SettlementPriceReference | None = None,
    quantity_reference: SettlementQuantityReference | None = None,
    evidence_reference: str | None = None,
) -> SettlementActionResult:
    """Record the product-defined final settlement event using the effective/elected method."""
    if not isinstance(state, SettlementState):
        raise TypeError("state must be a SettlementState")
    if not isinstance(dates, SettlementDateSchedule):
        raise TypeError("dates must be a SettlementDateSchedule")
    rid = SettlementRecordId(record_id)
    if state.get_record(rid) is not None:
        raise ValueError(f"Duplicate settlement record_id {str(rid)!r}")

    eff_method = SettlementMethod(method) if method is not None else state.effective_method
    if event_kind is not None:
        eff_kind = SettlementLifecycleEventKind(event_kind)
    elif eff_method in {SettlementMethod.PHYSICAL, SettlementMethod.NET_PHYSICAL, SettlementMethod.GROSS_PHYSICAL}:
        eff_kind = SettlementLifecycleEventKind.PHYSICAL_DELIVERY_SETTLEMENT
    else:
        eff_kind = SettlementLifecycleEventKind.FINAL_VARIATION_SETTLEMENT

    record = SettlementLifecycleRecord(
        record_id=rid,
        instrument_id=state.instrument_id,
        event_kind=eff_kind,
        method=eff_method,
        status=SettlementLifecycleStatus.CALCULATED,
        dates=dates,
        obligations=tuple(obligations),
        settlement_result=settlement_result,
        price_reference=price_reference or state.latest_price,
        quantity_reference=quantity_reference or state.latest_quantity,
        source_id=source_id,
        evidence_reference=evidence_reference,
    )
    new_state = replace(
        state,
        status=SettlementLifecycleStatus.CALCULATED,
        dates=state.dates.merge_from(dates),
        records=(*state.records, record),
    )

    occurred = (
        dates.final_settlement_date
        or dates.settlement_calculation_date
        or dates.settlement_due_date
        or dates.settlement_reference_date
    )
    if occurred is None:
        raise ValueError("SettlementDateSchedule must specify at least one date for final settlement")

    obs = ObservedEvent(
        event_id=f"EVT:FINAL_SETT:{rid}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.FINAL_SETTLEMENT,
        status=LifecycleEventStatus.OCCURRED,
        occurred_at=occurred,
        source_id=record.source_id,
        evidence_reference=evidence_reference,
        payload={
            "settlement_event_kind": eff_kind.value,
            "record_id": str(rid),
            "method": eff_method.value,
            "obligation_ids": tuple(item.obligation_id for item in record.obligations),
            "obligation_count": len(record.obligations),
            "final_settlement_date": dates.final_settlement_date.isoformat()
            if dates.final_settlement_date is not None
            else None,
        },
    )
    return SettlementActionResult(state=new_state, event=obs.to_lifecycle_event(), record=record)
