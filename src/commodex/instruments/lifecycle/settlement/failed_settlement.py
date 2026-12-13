"""Failed settlement recording without automatic dispute/default resolution (Section 14.3)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.types import ObservedEvent
from ..types import _temporal_point
from .types import (
    SettlementActionResult,
    SettlementLifecycleEventKind,
    SettlementLifecycleStatus,
    SettlementRecordId,
    SettlementState,
)

__all__ = ("record_failed_settlement",)


def record_failed_settlement(
    state: SettlementState,
    *,
    record_id: SettlementRecordId | str,
    failed_at: date | datetime | UTCTimestamp,
    reason: str,
    source_id: str,
    failure_category: str = "settlement_failure",
    evidence_reference: str | None = None,
) -> SettlementActionResult:
    """Record a settlement failure status on ``record_id`` without silently resolving default."""
    if not isinstance(state, SettlementState):
        raise TypeError("state must be a SettlementState")
    rid = SettlementRecordId(record_id)
    target = state.get_record(rid)
    if target is None:
        raise KeyError(f"Unknown settlement record_id {str(rid)!r}")
    if target.status in {
        SettlementLifecycleStatus.COMPLETED,
        SettlementLifecycleStatus.REVERSED,
        SettlementLifecycleStatus.SUPERSEDED,
    }:
        raise ValueError(
            f"Cannot mark settlement {str(rid)!r} FAILED from status {target.status.value!r}"
        )

    at = _temporal_point(failed_at, "failed_at")
    assert at is not None
    why = _text(reason, "reason")
    src = _text(source_id, "source_id")
    cat = _text(failure_category, "failure_category")

    failed_target = replace(
        target,
        status=SettlementLifecycleStatus.FAILED,
        failure_reason=why,
        metadata={**dict(target.metadata), "failure_category": cat},
    )
    updated_records = tuple(
        failed_target if r.record_id == rid else r for r in state.records
    )
    new_state = replace(
        state,
        status=SettlementLifecycleStatus.FAILED,
        records=updated_records,
    )

    obs = ObservedEvent(
        event_id=f"EVT:SETT_FAIL:{rid}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.PAYMENT_FAILURE,
        status=LifecycleEventStatus.FAILED,
        occurred_at=at,
        source_id=src,
        evidence_reference=evidence_reference,
        payload={
            "settlement_event_kind": SettlementLifecycleEventKind.FAILED_SETTLEMENT.value,
            "record_id": str(rid),
            "failure_category": cat,
            "reason": why,
        },
    )
    return SettlementActionResult(
        state=new_state, event=obs.to_lifecycle_event(), record=failed_target
    )
