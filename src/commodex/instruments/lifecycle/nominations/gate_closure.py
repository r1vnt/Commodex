"""Gate closure specifications, enforcement, and closure events (Section 11.1)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime

from ....core.calendar.types import DateRange, DeliveryPeriod, UTCTimestamp
from ...specifications.identifiers import InstrumentId, _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.types import ObservedEvent
from ..types import TemporalPoint, _opt_text, _temporal_point, _validate_timezone
from .types import (
    GateClosureId,
    GateClosureStatus,
    NominationActionResult,
    NominationEventKind,
    NominationRecord,
    NominationState,
    NominationStatus,
)

__all__ = (
    "GateClosureSpec",
    "is_gate_closed",
    "check_gate_open",
    "close_gate",
    "grant_emergency_gate_override",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class GateClosureSpec:
    """Contractual or system-operator gate closure cutoff for a delivery interval."""

    gate_closure_id: GateClosureId
    instrument_id: InstrumentId
    closes_at: TemporalPoint
    delivery_point: str | None = None
    delivery_period: DateRange | DeliveryPeriod | None = None
    timezone: str | None = None
    calendar_id: str | None = None
    allow_emergency_renomination: bool = False
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "gate_closure_id", GateClosureId(self.gate_closure_id))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        cl = _temporal_point(self.closes_at, "closes_at")
        if cl is None:
            raise ValueError("closes_at is required")
        object.__setattr__(self, "closes_at", cl)
        object.__setattr__(
            self, "delivery_point", _opt_text(self.delivery_point, "delivery_point")
        )
        if self.delivery_period is not None and not isinstance(
            self.delivery_period, (DateRange, DeliveryPeriod)
        ):
            raise TypeError("delivery_period must be a DateRange or DeliveryPeriod")
        object.__setattr__(self, "timezone", _validate_timezone(self.timezone))
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        if type(self.allow_emergency_renomination) is not bool:
            raise TypeError("allow_emergency_renomination must be a bool")


def _past_cutoff(closes_at: TemporalPoint, reference: TemporalPoint) -> bool:
    if type(closes_at) is type(reference):
        return reference >= closes_at
    ref_day = reference if type(reference) is date else reference.value.date()
    close_day = closes_at if type(closes_at) is date else closes_at.value.date()
    return ref_day > close_day


def is_gate_closed(
    state_or_spec: NominationState | GateClosureSpec,
    reference_time: date | datetime | UTCTimestamp | None = None,
) -> bool:
    """Return True if the nomination gate is closed (either in state or past ``closes_at``)."""
    if isinstance(state_or_spec, NominationState):
        return state_or_spec.gate_status is GateClosureStatus.CLOSED
    if isinstance(state_or_spec, GateClosureSpec):
        if reference_time is None:
            raise ValueError("reference_time is required when checking a GateClosureSpec")
        ref = _temporal_point(reference_time, "reference_time")
        assert ref is not None
        return _past_cutoff(state_or_spec.closes_at, ref)
    raise TypeError("state_or_spec must be a NominationState or GateClosureSpec")


def check_gate_open(
    state: NominationState,
    *,
    gate_spec: GateClosureSpec | None = None,
    reference_time: date | datetime | UTCTimestamp | None = None,
    is_emergency: bool = False,
) -> None:
    """Raise ``ValueError`` if further nomination submissions are restricted by gate closure."""
    if not isinstance(state, NominationState):
        raise TypeError("state must be a NominationState")

    closed_by_state = state.gate_status is GateClosureStatus.CLOSED
    override_active = state.gate_status is GateClosureStatus.EMERGENCY_OVERRIDE
    closed_by_spec = (
        gate_spec is not None
        and reference_time is not None
        and is_gate_closed(gate_spec, reference_time)
    )

    if not closed_by_state and not closed_by_spec:
        return

    if is_emergency and (
        override_active
        or (gate_spec is not None and gate_spec.allow_emergency_renomination)
    ):
        return

    raise ValueError("Nomination gate is closed; further submissions are restricted")


def close_gate(
    state: NominationState,
    *,
    closed_at: date | datetime | UTCTimestamp,
    gate_spec: GateClosureSpec | None = None,
    source_id: str = "system_operator",
    reason: str | None = None,
    evidence_reference: str | None = None,
) -> NominationActionResult:
    """Transition the nomination gate to ``CLOSED``, locking active nominations."""
    if not isinstance(state, NominationState):
        raise TypeError("state must be a NominationState")
    at = _temporal_point(closed_at, "closed_at")
    assert at is not None
    src = _text(source_id, "source_id")

    locked_noms: list[NominationRecord] = []
    for rec in state.nominations:
        if rec.status in {
            NominationStatus.SUBMITTED,
            NominationStatus.CONFIRMED,
            NominationStatus.PARTIALLY_CONFIRMED,
        }:
            locked_noms.append(replace(rec, status=NominationStatus.LOCKED))
        else:
            locked_noms.append(rec)

    new_state = replace(
        state,
        nominations=tuple(locked_noms),
        gate_status=GateClosureStatus.CLOSED,
        gate_closed_at=at,
    )
    obs = ObservedEvent(
        event_id=f"EVT:GATE_CLOSE:{state.instrument_id}:{gate_spec.gate_closure_id if gate_spec else 'DEFAULT'}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.NOMINATION_DEADLINE,
        status=LifecycleEventStatus.OCCURRED,
        occurred_at=at,
        source_id=src,
        evidence_reference=evidence_reference,
        payload={
            "nomination_event_kind": NominationEventKind.GATE_CLOSURE.value,
            "gate_closure_id": str(gate_spec.gate_closure_id) if gate_spec else None,
            "gate_status": GateClosureStatus.CLOSED.value,
            "reason": reason,
        },
    )
    return NominationActionResult(state=new_state, event=obs.to_lifecycle_event())


def grant_emergency_gate_override(
    state: NominationState,
    *,
    granted_at: date | datetime | UTCTimestamp,
    reason: str,
    source_id: str,
    evidence_reference: str | None = None,
) -> NominationActionResult:
    """Explicitly record an externally authorised emergency override after gate closure."""
    if not isinstance(state, NominationState):
        raise TypeError("state must be a NominationState")
    if state.gate_status is not GateClosureStatus.CLOSED:
        raise ValueError("Emergency gate override applies only to a CLOSED gate")
    at = _temporal_point(granted_at, "granted_at")
    assert at is not None
    why = _text(reason, "reason")
    src = _text(source_id, "source_id")

    new_state = replace(state, gate_status=GateClosureStatus.EMERGENCY_OVERRIDE)
    obs = ObservedEvent(
        event_id=f"EVT:GATE_OVERRIDE:{state.instrument_id}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.AMENDMENT,
        status=LifecycleEventStatus.OCCURRED,
        occurred_at=at,
        source_id=src,
        evidence_reference=evidence_reference,
        payload={
            "nomination_event_kind": NominationEventKind.GATE_CLOSURE.value,
            "gate_status": GateClosureStatus.EMERGENCY_OVERRIDE.value,
            "reason": why,
        },
    )
    return NominationActionResult(state=new_state, event=obs.to_lifecycle_event())
