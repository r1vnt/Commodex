"""Settlement corrections and reversals preserving immutable audit history (Section 14.3)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.types import ObservedEvent
from ..types import _temporal_point
from .types import (
    SettlementActionResult,
    SettlementAdjustment,
    SettlementDateSchedule,
    SettlementLifecycleEventKind,
    SettlementLifecycleRecord,
    SettlementLifecycleStatus,
    SettlementObligation,
    SettlementRecordId,
    SettlementState,
)

__all__ = (
    "record_settlement_correction",
    "record_settlement_reversal",
)


def record_settlement_correction(
    state: SettlementState,
    *,
    record_id: SettlementRecordId | str,
    supersedes_record_id: SettlementRecordId | str,
    dates: SettlementDateSchedule,
    reason: str,
    source_id: str,
    obligations: Iterable[SettlementObligation] = (),
    adjustment: SettlementAdjustment | None = None,
    evidence_reference: str | None = None,
) -> SettlementActionResult:
    """Record a corrected settlement superseding an earlier record while keeping it immutable."""
    if not isinstance(state, SettlementState):
        raise TypeError("state must be a SettlementState")
    rid = SettlementRecordId(record_id)
    if state.get_record(rid) is not None:
        raise ValueError(f"Duplicate settlement record_id {str(rid)!r}")

    sup_id = SettlementRecordId(supersedes_record_id)
    prior = state.get_record(sup_id)
    if prior is None:
        raise KeyError(f"Unknown supersedes_record_id {str(sup_id)!r}")
    if prior.status in {SettlementLifecycleStatus.SUPERSEDED, SettlementLifecycleStatus.REVERSED}:
        raise ValueError(
            f"Cannot correct record {str(sup_id)!r} already in status {prior.status.value!r}"
        )

    why = _text(reason, "reason")
    src = _text(source_id, "source_id")
    if adjustment is not None and not isinstance(adjustment, SettlementAdjustment):
        raise TypeError("adjustment must be a SettlementAdjustment")

    corrected = SettlementLifecycleRecord(
        record_id=rid,
        instrument_id=state.instrument_id,
        event_kind=SettlementLifecycleEventKind.CORRECTED_SETTLEMENT,
        method=prior.method,
        status=SettlementLifecycleStatus.CALCULATED,
        dates=dates,
        obligations=tuple(obligations),
        supersedes_record_id=sup_id,
        source_id=src,
        evidence_reference=evidence_reference,
        metadata={"correction_reason": why},
    )

    updated_records = tuple(
        replace(r, status=SettlementLifecycleStatus.SUPERSEDED) if r.record_id == sup_id else r
        for r in state.records
    ) + (corrected,)
    new_adjustments = (*state.adjustments, adjustment) if adjustment is not None else state.adjustments
    new_state = replace(
        state,
        dates=state.dates.merge_from(dates),
        records=updated_records,
        adjustments=new_adjustments,
    )

    occurred = (
        dates.settlement_calculation_date
        or dates.settlement_due_date
        or dates.settlement_reference_date
    )
    if occurred is None:
        raise ValueError("SettlementDateSchedule must specify at least one date for correction")

    obs = ObservedEvent(
        event_id=f"EVT:SETT_CORR:{rid}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.CORRECTION,
        status=LifecycleEventStatus.OCCURRED,
        occurred_at=occurred,
        source_id=src,
        evidence_reference=evidence_reference,
        payload={
            "settlement_event_kind": SettlementLifecycleEventKind.CORRECTED_SETTLEMENT.value,
            "record_id": str(rid),
            "supersedes_record_id": str(sup_id),
            "reason": why,
        },
    )
    return SettlementActionResult(state=new_state, event=obs.to_lifecycle_event(), record=corrected)


def record_settlement_reversal(
    state: SettlementState,
    *,
    record_id: SettlementRecordId | str,
    reverses_record_id: SettlementRecordId | str,
    reversed_at: date | datetime | UTCTimestamp,
    reason: str,
    source_id: str,
    evidence_reference: str | None = None,
) -> SettlementActionResult:
    """Record an explicit settlement reversal without deleting the original record."""
    if not isinstance(state, SettlementState):
        raise TypeError("state must be a SettlementState")
    rid = SettlementRecordId(record_id)
    if state.get_record(rid) is not None:
        raise ValueError(f"Duplicate settlement record_id {str(rid)!r}")

    rev_id = SettlementRecordId(reverses_record_id)
    prior = state.get_record(rev_id)
    if prior is None:
        raise KeyError(f"Unknown reverses_record_id {str(rev_id)!r}")
    if prior.status is SettlementLifecycleStatus.REVERSED:
        raise ValueError(f"Record {str(rev_id)!r} is already reversed")

    at = _temporal_point(reversed_at, "reversed_at")
    assert at is not None
    why = _text(reason, "reason")
    src = _text(source_id, "source_id")

    reversal_rec = SettlementLifecycleRecord(
        record_id=rid,
        instrument_id=state.instrument_id,
        event_kind=SettlementLifecycleEventKind.REVERSED_SETTLEMENT,
        method=prior.method,
        status=SettlementLifecycleStatus.REVERSED,
        dates=SettlementDateSchedule(settlement_calculation_date=at),
        related_record_id=rev_id,
        source_id=src,
        evidence_reference=evidence_reference,
        metadata={"reversal_reason": why},
    )

    updated_records = tuple(
        replace(r, status=SettlementLifecycleStatus.REVERSED) if r.record_id == rev_id else r
        for r in state.records
    ) + (reversal_rec,)
    new_state = replace(state, records=updated_records)

    obs = ObservedEvent(
        event_id=f"EVT:SETT_REV:{rid}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.CORRECTION,
        status=LifecycleEventStatus.CANCELLED,
        occurred_at=at,
        source_id=src,
        evidence_reference=evidence_reference,
        payload={
            "settlement_event_kind": SettlementLifecycleEventKind.REVERSED_SETTLEMENT.value,
            "record_id": str(rid),
            "reverses_record_id": str(rev_id),
            "reason": why,
        },
    )
    return SettlementActionResult(state=new_state, event=obs.to_lifecycle_event(), record=reversal_rec)
