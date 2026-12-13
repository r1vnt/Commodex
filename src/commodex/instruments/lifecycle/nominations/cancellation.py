"""Nomination cancellation processing prior to gate closure (Section 11.1)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.types import ObservedEvent
from ..types import _temporal_point
from .gate_closure import GateClosureSpec, check_gate_open
from .types import (
    NominationActionResult,
    NominationId,
    NominationState,
    NominationStatus,
    QuantityStage,
    convert_nomination_quantity,
)

__all__ = ("cancel_nomination",)


def cancel_nomination(
    state: NominationState,
    *,
    nomination_id: NominationId | str,
    cancelled_at: date | datetime | UTCTimestamp,
    reason: str,
    source_id: str,
    cancelled_by: str | None = None,
    gate_spec: GateClosureSpec | None = None,
    is_emergency: bool = False,
    evidence_reference: str | None = None,
) -> NominationActionResult:
    """Cancel a nomination record prior to gate closure (preserving full audit history)."""
    if not isinstance(state, NominationState):
        raise TypeError("state must be a NominationState")

    nid = NominationId(nomination_id)
    target = state.get_nomination(nid)
    if target is None:
        raise KeyError(f"Unknown nomination_id {str(nid)!r}")
    if target.status in {NominationStatus.CANCELLED, NominationStatus.SUPERSEDED}:
        raise ValueError(
            f"Cannot cancel nomination {str(nid)!r} in status {target.status.value!r}"
        )

    at = _temporal_point(cancelled_at, "cancelled_at")
    assert at is not None
    why = _text(reason, "reason")
    src = _text(source_id, "source_id")

    check_gate_open(state, gate_spec=gate_spec, reference_time=at, is_emergency=is_emergency)

    updated_noms = tuple(
        replace(r, status=NominationStatus.CANCELLED, reason=why) if r.nomination_id == nid else r
        for r in state.nominations
    )

    provisional_state = replace(state, nominations=updated_noms)
    next_active = provisional_state.active_nomination()

    assert state.quantities is not None
    if next_active is None:
        new_ledger = (
            state.quantities.with_stage(QuantityStage.NOMINATED, None)
            .with_stage(QuantityStage.CONFIRMED, None)
            .with_stage(QuantityStage.SCHEDULED, None)
        )
    else:
        nom_qty = convert_nomination_quantity(
            next_active.nominated_quantity, next_active.quantity_unit, state.quantity_unit
        )
        conf_qty = (
            convert_nomination_quantity(
                next_active.confirmed_quantity, next_active.quantity_unit, state.quantity_unit
            )
            if next_active.confirmed_quantity is not None
            else None
        )
        sched_qty = (
            convert_nomination_quantity(
                next_active.scheduled_quantity, next_active.quantity_unit, state.quantity_unit
            )
            if next_active.scheduled_quantity is not None
            else None
        )
        new_ledger = (
            state.quantities.with_stage(QuantityStage.NOMINATED, nom_qty)
            .with_stage(QuantityStage.CONFIRMED, conf_qty)
            .with_stage(QuantityStage.SCHEDULED, sched_qty)
        )

    new_state = replace(provisional_state, quantities=new_ledger)

    obs = ObservedEvent(
        event_id=f"EVT:NOM_CANCEL:{nid}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.CANCELLATION,
        status=LifecycleEventStatus.CANCELLED,
        occurred_at=at,
        source_id=src,
        evidence_reference=evidence_reference,
        payload={
            "nomination_id": str(nid),
            "reason": why,
            "cancelled_by": cancelled_by,
        },
    )
    return NominationActionResult(state=new_state, event=obs.to_lifecycle_event())
