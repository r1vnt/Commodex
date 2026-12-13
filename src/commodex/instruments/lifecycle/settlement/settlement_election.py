"""Contractual settlement method election (e.g. ICE Brent EFP vs Brent Index cash) (Section 14.2)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import replace
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.types import ObservedEvent
from ..types import LifecycleDeadline, _temporal_point
from .types import (
    SettlementActionResult,
    SettlementElectionId,
    SettlementElectionRecord,
    SettlementMethod,
    SettlementState,
)

__all__ = ("record_settlement_election",)


def record_settlement_election(
    state: SettlementState,
    *,
    election_id: SettlementElectionId | str,
    electing_party_id: str,
    elected_method: SettlementMethod | str,
    elected_at: date | datetime | UTCTimestamp,
    mechanism_code: str | None = None,
    permitted_methods: Iterable[SettlementMethod | str] = (),
    deadline: LifecycleDeadline | None = None,
    source_id: str | None = None,
    reason: str | None = None,
    evidence_reference: str | None = None,
    metadata: Mapping[str, object] | None = None,
) -> SettlementActionResult:
    """Record a valid contractual settlement election (such as EFP vs cash index settlement)."""
    if not isinstance(state, SettlementState):
        raise TypeError("state must be a SettlementState")
    eid = SettlementElectionId(election_id)
    if any(e.election_id == eid for e in state.elections):
        raise ValueError(f"Duplicate election_id {str(eid)!r}")

    method = SettlementMethod(elected_method)
    permitted = tuple(SettlementMethod(m) for m in permitted_methods)
    if permitted and method not in permitted:
        raise ValueError(
            f"Elected method {method.value!r} is not among contractually permitted methods "
            f"{[m.value for m in permitted]!r}"
        )

    at = _temporal_point(elected_at, "elected_at")
    assert at is not None
    if deadline is not None:
        if type(at) is type(deadline.deadline_at) and deadline.is_past(at):
            raise ValueError(f"Settlement election deadline {deadline.deadline_id!r} has passed")
        if type(at) is not type(deadline.deadline_at):
            at_day = at if type(at) is date else at.value.date()
            dl_day = (
                deadline.deadline_at
                if type(deadline.deadline_at) is date
                else deadline.deadline_at.value.date()
            )
            if at_day > dl_day:
                raise ValueError(f"Settlement election deadline {deadline.deadline_id!r} has passed")

    election = SettlementElectionRecord(
        election_id=eid,
        instrument_id=state.instrument_id,
        electing_party_id=electing_party_id,
        elected_method=method,
        elected_at=at,
        mechanism_code=mechanism_code,
        reason=reason,
        source_id=source_id or electing_party_id,
        evidence_reference=evidence_reference,
        metadata=metadata or {},
    )
    new_state = replace(state, elections=(*state.elections, election))

    obs = ObservedEvent(
        event_id=f"EVT:SETT_ELECT:{eid}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.AMENDMENT,
        status=LifecycleEventStatus.CONFIRMED,
        occurred_at=at,
        source_id=election.source_id,
        evidence_reference=evidence_reference,
        payload={
            "election_id": str(eid),
            "electing_party_id": election.electing_party_id,
            "elected_method": election.elected_method.value,
            "mechanism_code": election.mechanism_code,
            "reason": election.reason,
        },
    )
    return SettlementActionResult(state=new_state, event=obs.to_lifecycle_event())
