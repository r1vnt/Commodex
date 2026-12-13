"""Initial nomination submission processing (Section 11.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

from ....core.calendar.types import DateRange, DeliveryPeriod, UTCTimestamp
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

__all__ = ("submit_initial_nomination",)


def submit_initial_nomination(
    state: NominationState,
    *,
    nomination_id: NominationId | str,
    nominating_party_id: str,
    nominated_quantity: Decimal | int,
    submitted_at: date | datetime | UTCTimestamp,
    quantity_unit: str | None = None,
    counterparty_id: str | None = None,
    delivery_point: str | None = None,
    delivery_period: DateRange | DeliveryPeriod | None = None,
    effective_at: date | datetime | UTCTimestamp | None = None,
    window_spec: NominationWindowSpec | None = None,
    deadline: LifecycleDeadline | None = None,
    gate_spec: GateClosureSpec | None = None,
    source_id: str | None = None,
    evidence_reference: str | None = None,
    metadata: Mapping[str, object] | None = None,
) -> NominationActionResult:
    """Record an initial nomination submission.

    Updates ``quantities.nominated_quantity`` only — never assumes confirmation,
    scheduling, physical flow, or delivery.
    """
    if not isinstance(state, NominationState):
        raise TypeError("state must be a NominationState")

    nid = NominationId(nomination_id)
    if state.get_nomination(nid) is not None:
        raise ValueError(f"Duplicate nomination_id {str(nid)!r}")

    if state.active_nomination() is not None:
        raise ValueError(
            "An active nomination already exists; use submit_renomination() or revise_nomination()"
        )

    sub_at = _temporal_point(submitted_at, "submitted_at")
    assert sub_at is not None

    check_gate_open(state, gate_spec=gate_spec, reference_time=sub_at)
    if window_spec is not None and not is_nomination_window_open(window_spec, sub_at):
        raise ValueError(f"Nomination window {window_spec.window_id!r} is not open at {sub_at!r}")
    if deadline is not None and is_nomination_deadline_passed(deadline, sub_at):
        raise ValueError(f"Nomination deadline {deadline.deadline_id!r} has passed at {sub_at!r}")

    unit = state.quantity_unit if quantity_unit is None else _text(quantity_unit, "quantity_unit")
    qty_in_state_unit = convert_nomination_quantity(nominated_quantity, unit, state.quantity_unit)

    record = NominationRecord(
        nomination_id=nid,
        instrument_id=state.instrument_id,
        kind=NominationKind.INITIAL,
        status=NominationStatus.SUBMITTED,
        nominating_party_id=nominating_party_id,
        counterparty_id=counterparty_id,
        delivery_point=delivery_point or state.delivery_point,
        delivery_period=delivery_period or state.delivery_period,
        nominated_quantity=Decimal(nominated_quantity)
        if isinstance(nominated_quantity, int)
        else nominated_quantity,
        quantity_unit=unit,
        submitted_at=sub_at,
        effective_at=effective_at,
        revision_number=1,
        source_id=source_id or nominating_party_id,
        evidence_reference=evidence_reference,
        metadata=metadata or {},
    )

    assert state.quantities is not None
    new_ledger = state.quantities.with_stage(QuantityStage.NOMINATED, qty_in_state_unit)
    new_state = replace(
        state,
        quantities=new_ledger,
        nominations=(*state.nominations, record),
    )

    obs = ObservedEvent(
        event_id=f"EVT:NOM_INIT:{nid}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.NOMINATION,
        status=LifecycleEventStatus.OCCURRED,
        occurred_at=sub_at,
        source_id=record.source_id or nominating_party_id,
        evidence_reference=evidence_reference,
        payload={
            "nomination_event_kind": NominationEventKind.INITIAL_NOMINATION.value,
            "nomination_id": str(nid),
            "nominating_party_id": record.nominating_party_id,
            "nominated_quantity": str(record.nominated_quantity),
            "quantity_unit": record.quantity_unit,
            "state_unit_quantity": str(qty_in_state_unit),
            "state_quantity_unit": state.quantity_unit,
        },
    )
    return NominationActionResult(state=new_state, event=obs.to_lifecycle_event())
