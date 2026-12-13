"""Renomination submission processing and supersession chain (Section 11.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.types import ObservedEvent
from ..types import LifecycleDeadline, _temporal_point
from .gate_closure import GateClosureSpec, check_gate_open
from .nomination_deadlines import is_nomination_deadline_passed
from .nomination_windows import NominationWindowSpec, is_nomination_window_open
from .types import (
    NominationActionResult,
    NominationEventKind,
    NominationId,
    NominationKind,
    NominationRecord,
    NominationState,
    NominationStatus,
    QuantityStage,
    convert_nomination_quantity,
)

__all__ = ("submit_renomination",)


def submit_renomination(
    state: NominationState,
    *,
    nomination_id: NominationId | str,
    nominating_party_id: str,
    nominated_quantity: Decimal | int,
    submitted_at: date | datetime | UTCTimestamp,
    supersedes_nomination_id: NominationId | str | None = None,
    quantity_unit: str | None = None,
    counterparty_id: str | None = None,
    effective_at: date | datetime | UTCTimestamp | None = None,
    window_spec: NominationWindowSpec | None = None,
    deadline: LifecycleDeadline | None = None,
    gate_spec: GateClosureSpec | None = None,
    is_emergency: bool = False,
    reason: str | None = None,
    source_id: str | None = None,
    evidence_reference: str | None = None,
    metadata: Mapping[str, object] | None = None,
) -> NominationActionResult:
    """Record a permitted renomination superseding an earlier nomination.

    Updates ``quantities.nominated_quantity`` and clears ``confirmed_quantity``
    and ``scheduled_quantity`` pending re-confirmation of the new nomination.
    """
    if not isinstance(state, NominationState):
        raise TypeError("state must be a NominationState")

    if state.convention is not None and not state.convention.allow_renomination and not is_emergency:
        raise ValueError("Renomination is not permitted under the attached DeliveryNominationConvention")

    nid = NominationId(nomination_id)
    if state.get_nomination(nid) is not None:
        raise ValueError(f"Duplicate nomination_id {str(nid)!r}")

    if supersedes_nomination_id is not None:
        target_id = NominationId(supersedes_nomination_id)
        prior = state.get_nomination(target_id)
        if prior is None:
            raise KeyError(f"Unknown supersedes_nomination_id {str(target_id)!r}")
    else:
        prior = state.active_nomination()
        if prior is None:
            raise ValueError("No active nomination to renominate; submit an initial nomination first")

    if prior.status in {NominationStatus.CANCELLED, NominationStatus.SUPERSEDED}:
        raise ValueError(
            f"Cannot renominate over nomination {str(prior.nomination_id)!r} in status {prior.status.value!r}"
        )

    sub_at = _temporal_point(submitted_at, "submitted_at")
    assert sub_at is not None

    check_gate_open(state, gate_spec=gate_spec, reference_time=sub_at, is_emergency=is_emergency)
    if window_spec is not None and not is_emergency and not is_nomination_window_open(window_spec, sub_at):
        raise ValueError(f"Renomination window {window_spec.window_id!r} is not open at {sub_at!r}")
    if deadline is not None and not is_emergency and is_nomination_deadline_passed(deadline, sub_at):
        raise ValueError(f"Renomination deadline {deadline.deadline_id!r} has passed at {sub_at!r}")

    unit = state.quantity_unit if quantity_unit is None else _text(quantity_unit, "quantity_unit")
    qty_in_state_unit = convert_nomination_quantity(nominated_quantity, unit, state.quantity_unit)

    record = NominationRecord(
        nomination_id=nid,
        instrument_id=state.instrument_id,
        kind=NominationKind.RENOMINATION,
        status=NominationStatus.SUBMITTED,
        nominating_party_id=nominating_party_id,
        counterparty_id=counterparty_id or prior.counterparty_id,
        delivery_point=prior.delivery_point or state.delivery_point,
        delivery_period=prior.delivery_period or state.delivery_period,
        nominated_quantity=Decimal(nominated_quantity)
        if isinstance(nominated_quantity, int)
        else nominated_quantity,
        quantity_unit=unit,
        submitted_at=sub_at,
        effective_at=effective_at,
        supersedes_nomination_id=prior.nomination_id,
        revision_number=prior.revision_number + 1,
        reason=reason,
        source_id=source_id or nominating_party_id,
        evidence_reference=evidence_reference,
        metadata=metadata or {},
    )

    updated_noms = tuple(
        replace(r, status=NominationStatus.SUPERSEDED) if r.nomination_id == prior.nomination_id else r
        for r in state.nominations
    ) + (record,)

    assert state.quantities is not None
    new_ledger = (
        state.quantities.with_stage(QuantityStage.NOMINATED, qty_in_state_unit)
        .with_stage(QuantityStage.CONFIRMED, None)
        .with_stage(QuantityStage.SCHEDULED, None)
    )
    new_state = replace(
        state,
        quantities=new_ledger,
        nominations=updated_noms,
    )

    obs = ObservedEvent(
        event_id=f"EVT:RENOM:{nid}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.RENOMINATION,
        status=LifecycleEventStatus.OCCURRED,
        occurred_at=sub_at,
        source_id=record.source_id or nominating_party_id,
        evidence_reference=evidence_reference,
        payload={
            "nomination_event_kind": NominationEventKind.RENOMINATION.value,
            "nomination_id": str(nid),
            "supersedes_nomination_id": str(prior.nomination_id),
            "revision_number": record.revision_number,
            "nominated_quantity": str(record.nominated_quantity),
            "quantity_unit": record.quantity_unit,
            "is_emergency": is_emergency,
            "reason": reason,
        },
    )
    return NominationActionResult(state=new_state, event=obs.to_lifecycle_event())
