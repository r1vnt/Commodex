"""True-up settlement lifecycle tracking delegating amount calculation to Core Conventions (Section 14.3)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ....core.conventions.settlement.provisional import true_up_amount
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.types import ObservedEvent
from ..types import _temporal_point
from .types import (
    CashObligation,
    SettlementActionResult,
    SettlementDateSchedule,
    SettlementLifecycleEventKind,
    SettlementLifecycleRecord,
    SettlementLifecycleStatus,
    SettlementMethod,
    SettlementRecordId,
    SettlementState,
)

__all__ = ("record_true_up_settlement",)


def record_true_up_settlement(
    state: SettlementState,
    *,
    record_id: SettlementRecordId | str,
    provisional_record_id: SettlementRecordId | str,
    provisional_amount: Decimal | int,
    final_amount: Decimal | int,
    currency: str,
    payer_id: str,
    receiver_id: str,
    due_date: date,
    convention_id: str,
    reference_version: str,
    calculated_at: date | datetime | UTCTimestamp,
    source_id: str,
    dates: SettlementDateSchedule | None = None,
    evidence_reference: str | None = None,
) -> SettlementActionResult:
    """Compute true-up via Core ``true_up_amount(final, provisional)`` while preserving the provisional record."""
    if not isinstance(state, SettlementState):
        raise TypeError("state must be a SettlementState")
    rid = SettlementRecordId(record_id)
    if state.get_record(rid) is not None:
        raise ValueError(f"Duplicate settlement record_id {str(rid)!r}")

    prov_id = SettlementRecordId(provisional_record_id)
    prov_rec = state.get_record(prov_id)
    if prov_rec is None:
        raise KeyError(f"Unknown provisional_record_id {str(prov_id)!r}")
    if not prov_rec.is_provisional:
        raise ValueError(f"Record {str(prov_id)!r} is not a provisional settlement record")

    calc_pt = _temporal_point(calculated_at, "calculated_at")
    assert calc_pt is not None

    delta = true_up_amount(final_value=final_amount, provisional_value=provisional_amount)
    obligations: tuple[CashObligation, ...]
    if delta > 0:
        obligations = (
            CashObligation(
                obligation_id=f"OB:TRUEUP:{rid}",
                contract_id=str(state.instrument_id),
                payer_id=payer_id,
                receiver_id=receiver_id,
                due_date=due_date,
                convention_id=convention_id,
                reference_version=reference_version,
                amount=delta,
                currency=currency,
            ),
        )
    elif delta < 0:
        # Reverse payment direction when final value is below provisional amount
        obligations = (
            CashObligation(
                obligation_id=f"OB:TRUEUP:{rid}",
                contract_id=str(state.instrument_id),
                payer_id=receiver_id,
                receiver_id=payer_id,
                due_date=due_date,
                convention_id=convention_id,
                reference_version=reference_version,
                amount=abs(delta),
                currency=currency,
            ),
        )
    else:
        obligations = ()

    eff_dates = (
        dates
        if dates is not None
        else SettlementDateSchedule(
            settlement_calculation_date=calc_pt,
            settlement_due_date=due_date,
        )
    )
    record = SettlementLifecycleRecord(
        record_id=rid,
        instrument_id=state.instrument_id,
        event_kind=SettlementLifecycleEventKind.TRUE_UP_SETTLEMENT,
        method=SettlementMethod.CASH,
        status=SettlementLifecycleStatus.CALCULATED if obligations else SettlementLifecycleStatus.COMPLETED,
        dates=eff_dates,
        obligations=obligations,
        related_record_id=prov_id,
        source_id=source_id,
        evidence_reference=evidence_reference,
        metadata={
            "provisional_amount": str(provisional_amount),
            "final_amount": str(final_amount),
            "true_up_delta": str(delta),
            "currency": currency,
        },
    )

    # Original provisional record is preserved untouched!
    new_state = replace(
        state,
        status=record.status,
        dates=state.dates.merge_from(eff_dates),
        records=(*state.records, record),
    )

    obs = ObservedEvent(
        event_id=f"EVT:TRUE_UP:{rid}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.TRUE_UP,
        status=LifecycleEventStatus.OCCURRED,
        occurred_at=calc_pt,
        source_id=record.source_id,
        evidence_reference=evidence_reference,
        payload={
            "settlement_event_kind": SettlementLifecycleEventKind.TRUE_UP_SETTLEMENT.value,
            "record_id": str(rid),
            "provisional_record_id": str(prov_id),
            "true_up_delta": str(delta),
            "currency": currency,
        },
    )
    return SettlementActionResult(state=new_state, event=obs.to_lifecycle_event(), record=record)
