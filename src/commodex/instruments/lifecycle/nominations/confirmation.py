"""Nomination confirmation and scheduled quantity recording (Section 11.1)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.types import ObservedEvent
from ..types import TemporalPoint, _opt_text, _temporal_point
from .types import (
    NominationActionResult,
    NominationEventKind,
    NominationId,
    NominationState,
    NominationStatus,
    QuantityStage,
    convert_nomination_quantity,
)

__all__ = (
    "NominationConfirmationRecord",
    "confirm_nomination",
    "record_scheduled_quantity",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class NominationConfirmationRecord:
    """Structured audit record of an operator or counterparty nomination confirmation."""

    nomination_id: NominationId
    confirmed_quantity: Decimal
    quantity_unit: str
    confirmed_at: TemporalPoint
    source_id: str
    scheduled_quantity: Decimal | None = None
    confirmer_id: str | None = None
    matched: bool | None = None
    is_partial: bool = False
    evidence_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "nomination_id", NominationId(self.nomination_id))
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        at = _temporal_point(self.confirmed_at, "confirmed_at")
        if at is None:
            raise ValueError("confirmed_at is required")
        object.__setattr__(self, "confirmed_at", at)
        object.__setattr__(self, "source_id", _text(self.source_id, "source_id"))
        object.__setattr__(self, "confirmer_id", _opt_text(self.confirmer_id, "confirmer_id"))
        object.__setattr__(
            self, "evidence_reference", _opt_text(self.evidence_reference, "evidence_reference")
        )


def confirm_nomination(
    state: NominationState,
    *,
    nomination_id: NominationId | str,
    confirmed_quantity: Decimal | int,
    confirmed_at: date | datetime | UTCTimestamp,
    source_id: str,
    quantity_unit: str | None = None,
    scheduled_quantity: Decimal | int | None = None,
    confirmer_id: str | None = None,
    matched: bool | None = None,
    evidence_reference: str | None = None,
) -> NominationActionResult:
    """Record operator/counterparty confirmation of a submitted nomination.

    Updates ``quantities.confirmed_quantity`` and — only if explicitly supplied —
    ``quantities.scheduled_quantity``. Never assumes physical delivery or metering.
    """
    if not isinstance(state, NominationState):
        raise TypeError("state must be a NominationState")

    nid = NominationId(nomination_id)
    target = state.get_nomination(nid)
    if target is None:
        raise KeyError(f"Unknown nomination_id {str(nid)!r}")
    if target.status not in {NominationStatus.SUBMITTED, NominationStatus.PARTIALLY_CONFIRMED}:
        raise ValueError(
            f"Cannot confirm nomination {str(nid)!r} in status {target.status.value!r}"
        )

    if state.convention is not None and state.convention.matching_required and matched is False:
        raise ValueError(
            f"Nomination {str(nid)!r} cannot be confirmed because counterparty matching failed"
        )

    at = _temporal_point(confirmed_at, "confirmed_at")
    assert at is not None
    src = _text(source_id, "source_id")

    unit = state.quantity_unit if quantity_unit is None else _text(quantity_unit, "quantity_unit")
    conf_state = convert_nomination_quantity(confirmed_quantity, unit, state.quantity_unit)
    nom_state = convert_nomination_quantity(
        target.nominated_quantity, target.quantity_unit, state.quantity_unit
    )

    if conf_state > nom_state:
        raise ValueError(
            f"Confirmed quantity ({conf_state} {state.quantity_unit}) cannot exceed "
            f"nominated quantity ({nom_state} {state.quantity_unit})"
        )

    sched_state: Decimal | None = None
    if scheduled_quantity is not None:
        sched_state = convert_nomination_quantity(scheduled_quantity, unit, state.quantity_unit)

    is_partial = conf_state < nom_state
    new_status = (
        NominationStatus.PARTIALLY_CONFIRMED if is_partial else NominationStatus.CONFIRMED
    )
    conf_in_target_unit = convert_nomination_quantity(conf_state, state.quantity_unit, target.quantity_unit)
    sched_in_target_unit = (
        convert_nomination_quantity(sched_state, state.quantity_unit, target.quantity_unit)
        if sched_state is not None
        else target.scheduled_quantity
    )

    updated_noms = tuple(
        replace(
            r,
            status=new_status,
            confirmed_quantity=conf_in_target_unit,
            scheduled_quantity=sched_in_target_unit,
        )
        if r.nomination_id == nid
        else r
        for r in state.nominations
    )

    assert state.quantities is not None
    new_ledger = state.quantities.with_stage(QuantityStage.CONFIRMED, conf_state)
    if sched_state is not None:
        new_ledger = new_ledger.with_stage(QuantityStage.SCHEDULED, sched_state)

    new_state = replace(state, quantities=new_ledger, nominations=updated_noms)

    obs = ObservedEvent(
        event_id=f"EVT:NOM_CONF:{nid}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.NOMINATION,
        status=LifecycleEventStatus.CONFIRMED,
        occurred_at=at,
        source_id=src,
        evidence_reference=evidence_reference,
        payload={
            "nomination_event_kind": NominationEventKind.NOMINATION_CONFIRMATION.value,
            "nomination_id": str(nid),
            "confirmed_quantity": str(conf_state),
            "scheduled_quantity": str(sched_state) if sched_state is not None else None,
            "quantity_unit": state.quantity_unit,
            "is_partial": is_partial,
            "matched": matched,
            "confirmer_id": confirmer_id,
        },
    )
    return NominationActionResult(state=new_state, event=obs.to_lifecycle_event())


def record_scheduled_quantity(
    state: NominationState,
    *,
    scheduled_quantity: Decimal | int,
    scheduled_at: date | datetime | UTCTimestamp,
    source_id: str,
    quantity_unit: str | None = None,
    nomination_id: NominationId | str | None = None,
    evidence_reference: str | None = None,
) -> NominationActionResult:
    """Explicitly record the operator-scheduled quantity independently of confirmed quantity."""
    if not isinstance(state, NominationState):
        raise TypeError("state must be a NominationState")

    at = _temporal_point(scheduled_at, "scheduled_at")
    assert at is not None
    src = _text(source_id, "source_id")
    unit = state.quantity_unit if quantity_unit is None else _text(quantity_unit, "quantity_unit")
    sched_state = convert_nomination_quantity(scheduled_quantity, unit, state.quantity_unit)

    updated_noms = state.nominations
    target_id: NominationId | None = None
    if nomination_id is not None:
        target_id = NominationId(nomination_id)
        target = state.get_nomination(target_id)
        if target is None:
            raise KeyError(f"Unknown nomination_id {str(target_id)!r}")
        sched_in_target_unit = convert_nomination_quantity(
            sched_state, state.quantity_unit, target.quantity_unit
        )
        updated_noms = tuple(
            replace(r, scheduled_quantity=sched_in_target_unit) if r.nomination_id == target_id else r
            for r in state.nominations
        )

    assert state.quantities is not None
    new_ledger = state.quantities.with_stage(QuantityStage.SCHEDULED, sched_state)
    new_state = replace(state, quantities=new_ledger, nominations=updated_noms)

    obs = ObservedEvent(
        event_id=f"EVT:NOM_SCHED:{state.instrument_id}:{target_id or 'PERIOD'}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.NOMINATION,
        status=LifecycleEventStatus.CONFIRMED,
        occurred_at=at,
        source_id=src,
        evidence_reference=evidence_reference,
        payload={
            "nomination_event_kind": NominationEventKind.NOMINATION_CONFIRMATION.value,
            "stage": QuantityStage.SCHEDULED.value,
            "nomination_id": str(target_id) if target_id else None,
            "scheduled_quantity": str(sched_state),
            "quantity_unit": state.quantity_unit,
        },
    )
    return NominationActionResult(state=new_state, event=obs.to_lifecycle_event())
