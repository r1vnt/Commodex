"""Provisional settlement lifecycle tracking preserving immutable provisional records (Section 14.3)."""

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

__all__ = ("record_provisional_settlement",)


def record_provisional_settlement(
    state: SettlementState,
    *,
    record_id: SettlementRecordId | str,
    dates: SettlementDateSchedule,
    source_id: str,
    method: SettlementMethod | str | None = None,
    obligations: Iterable[SettlementObligation] = (),
    settlement_result: SettlementResult | None = None,
    price_reference: SettlementPriceReference | None = None,
    quantity_reference: SettlementQuantityReference | None = None,
    evidence_reference: str | None = None,
) -> SettlementActionResult:
    """Record a provisional settlement that remains permanently preserved alongside later final/true-up records."""
    if not isinstance(state, SettlementState):
        raise TypeError("state must be a SettlementState")
    if not isinstance(dates, SettlementDateSchedule):
        raise TypeError("dates must be a SettlementDateSchedule")
    rid = SettlementRecordId(record_id)
    if state.get_record(rid) is not None:
        raise ValueError(f"Duplicate settlement record_id {str(rid)!r}")

    obs_tuple = tuple(obligations)
    if method is not None:
        eff_method = SettlementMethod(method)
    else:
        has_cash = any(ob.obligation_type == "cash" for ob in obs_tuple)
        has_phys = any(ob.obligation_type == "physical" for ob in obs_tuple)
        if has_cash and has_phys:
            eff_method = SettlementMethod.HYBRID
        elif has_cash:
            eff_method = SettlementMethod.CASH
        elif has_phys:
            eff_method = SettlementMethod.PHYSICAL
        else:
            eff_method = state.effective_method

    record = SettlementLifecycleRecord(
        record_id=rid,
        instrument_id=state.instrument_id,
        event_kind=SettlementLifecycleEventKind.PROVISIONAL_SETTLEMENT,
        method=eff_method,
        status=SettlementLifecycleStatus.PROVISIONAL,
        dates=dates,
        obligations=obs_tuple,
        settlement_result=settlement_result,
        price_reference=price_reference or state.latest_price,
        quantity_reference=quantity_reference or state.latest_quantity,
        is_provisional=True,
        source_id=source_id,
        evidence_reference=evidence_reference,
    )
    new_state = replace(
        state,
        status=SettlementLifecycleStatus.PROVISIONAL,
        dates=state.dates.merge_from(dates),
        records=(*state.records, record),
    )

    occurred = (
        dates.settlement_calculation_date
        or dates.settlement_due_date
        or dates.settlement_reference_date
        or dates.cash_payment_date
    )
    if occurred is None:
        raise ValueError(
            "SettlementDateSchedule must specify at least one date for provisional settlement"
        )

    obs = ObservedEvent(
        event_id=f"EVT:PROV_SETT:{rid}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.PROVISIONAL_INVOICE,
        status=LifecycleEventStatus.OCCURRED,
        occurred_at=occurred,
        source_id=record.source_id,
        evidence_reference=evidence_reference,
        payload={
            "settlement_event_kind": SettlementLifecycleEventKind.PROVISIONAL_SETTLEMENT.value,
            "record_id": str(rid),
            "is_provisional": True,
            "obligation_ids": tuple(item.obligation_id for item in record.obligations),
            "obligation_count": len(record.obligations),
        },
    )
    return SettlementActionResult(state=new_state, event=obs.to_lifecycle_event(), record=record)
