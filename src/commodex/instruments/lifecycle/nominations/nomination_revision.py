"""Immutable nomination revisions and supersession history queries (Section 11.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.types import ObservedEvent
from ..types import _temporal_point
from .gate_closure import GateClosureSpec, check_gate_open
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

__all__ = (
    "revise_nomination",
    "get_nomination_revision_chain",
)


def revise_nomination(
    state: NominationState,
    *,
    nomination_id: NominationId | str,
    supersedes_nomination_id: NominationId | str,
    nominated_quantity: Decimal | int,
    revised_at: date | datetime | UTCTimestamp,
    reason: str,
    source_id: str,
    quantity_unit: str | None = None,
    gate_spec: GateClosureSpec | None = None,
    is_emergency: bool = False,
    evidence_reference: str | None = None,
    metadata: Mapping[str, object] | None = None,
) -> NominationActionResult:
    """Create an immutable corrective revision superseding an earlier nomination record."""
    if not isinstance(state, NominationState):
        raise TypeError("state must be a NominationState")

    nid = NominationId(nomination_id)
    if state.get_nomination(nid) is not None:
        raise ValueError(f"Duplicate nomination_id {str(nid)!r}")

    target_id = NominationId(supersedes_nomination_id)
    prior = state.get_nomination(target_id)
    if prior is None:
        raise KeyError(f"Unknown supersedes_nomination_id {str(target_id)!r}")
    if prior.status in {NominationStatus.CANCELLED, NominationStatus.SUPERSEDED}:
        raise ValueError(
            f"Cannot revise nomination {str(target_id)!r} in status {prior.status.value!r}"
        )

    at = _temporal_point(revised_at, "revised_at")
    assert at is not None
    why = _text(reason, "reason")
    src = _text(source_id, "source_id")

    check_gate_open(state, gate_spec=gate_spec, reference_time=at, is_emergency=is_emergency)

    unit = prior.quantity_unit if quantity_unit is None else _text(quantity_unit, "quantity_unit")
    qty_in_state_unit = convert_nomination_quantity(nominated_quantity, unit, state.quantity_unit)

    record = NominationRecord(
        nomination_id=nid,
        instrument_id=state.instrument_id,
        kind=NominationKind.REVISION,
        status=NominationStatus.SUBMITTED,
        nominating_party_id=prior.nominating_party_id,
        counterparty_id=prior.counterparty_id,
        delivery_point=prior.delivery_point,
        delivery_period=prior.delivery_period,
        nominated_quantity=Decimal(nominated_quantity)
        if isinstance(nominated_quantity, int)
        else nominated_quantity,
        quantity_unit=unit,
        submitted_at=at,
        effective_at=prior.effective_at,
        supersedes_nomination_id=prior.nomination_id,
        revision_number=prior.revision_number + 1,
        reason=why,
        source_id=src,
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
    new_state = replace(state, quantities=new_ledger, nominations=updated_noms)

    obs = ObservedEvent(
        event_id=f"EVT:NOM_REV:{nid}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.CORRECTION,
        status=LifecycleEventStatus.OCCURRED,
        occurred_at=at,
        source_id=src,
        evidence_reference=evidence_reference,
        payload={
            "nomination_event_kind": NominationEventKind.RENOMINATION.value,
            "revision_kind": "nomination_revision",
            "nomination_id": str(nid),
            "supersedes_nomination_id": str(prior.nomination_id),
            "revision_number": record.revision_number,
            "nominated_quantity": str(record.nominated_quantity),
            "quantity_unit": record.quantity_unit,
            "reason": why,
        },
    )
    return NominationActionResult(state=new_state, event=obs.to_lifecycle_event())


def get_nomination_revision_chain(
    state: NominationState,
    nomination_id: NominationId | str,
) -> tuple[NominationRecord, ...]:
    """Return the chronological supersession chain ending at ``nomination_id``."""
    if not isinstance(state, NominationState):
        raise TypeError("state must be a NominationState")
    current = state.get_nomination(nomination_id)
    if current is None:
        raise KeyError(f"Unknown nomination_id {str(nomination_id)!r}")

    chain: list[NominationRecord] = []
    seen: set[NominationId] = set()
    while current is not None:
        if current.nomination_id in seen:
            raise ValueError(f"Cycle detected in nomination supersession chain at {str(current.nomination_id)!r}")
        seen.add(current.nomination_id)
        chain.append(current)
        if current.supersedes_nomination_id is None:
            break
        current = state.get_nomination(current.supersedes_nomination_id)
    chain.reverse()
    return tuple(chain)
