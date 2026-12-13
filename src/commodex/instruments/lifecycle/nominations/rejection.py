"""Nomination rejection processing (Section 11.1)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime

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
)

__all__ = (
    "NominationRejectionRecord",
    "reject_nomination",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class NominationRejectionRecord:
    """Audit record of an operator or counterparty rejection of a nomination."""

    nomination_id: NominationId
    rejected_at: TemporalPoint
    reason: str
    source_id: str
    rejecting_party_id: str | None = None
    evidence_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "nomination_id", NominationId(self.nomination_id))
        at = _temporal_point(self.rejected_at, "rejected_at")
        if at is None:
            raise ValueError("rejected_at is required")
        object.__setattr__(self, "rejected_at", at)
        object.__setattr__(self, "reason", _text(self.reason, "reason"))
        object.__setattr__(self, "source_id", _text(self.source_id, "source_id"))
        object.__setattr__(
            self,
            "rejecting_party_id",
            _opt_text(self.rejecting_party_id, "rejecting_party_id"),
        )
        object.__setattr__(
            self, "evidence_reference", _opt_text(self.evidence_reference, "evidence_reference")
        )


def reject_nomination(
    state: NominationState,
    *,
    nomination_id: NominationId | str,
    rejected_at: date | datetime | UTCTimestamp,
    reason: str,
    source_id: str,
    rejecting_party_id: str | None = None,
    evidence_reference: str | None = None,
) -> NominationActionResult:
    """Record rejection of a nomination without inventing a fallback quantity."""
    if not isinstance(state, NominationState):
        raise TypeError("state must be a NominationState")

    nid = NominationId(nomination_id)
    target = state.get_nomination(nid)
    if target is None:
        raise KeyError(f"Unknown nomination_id {str(nid)!r}")
    if target.status in {
        NominationStatus.CANCELLED,
        NominationStatus.SUPERSEDED,
        NominationStatus.REJECTED,
    }:
        raise ValueError(
            f"Cannot reject nomination {str(nid)!r} in status {target.status.value!r}"
        )

    at = _temporal_point(rejected_at, "rejected_at")
    assert at is not None
    why = _text(reason, "reason")
    src = _text(source_id, "source_id")

    was_active = state.active_nomination() is not None and state.active_nomination().nomination_id == nid  # type: ignore[union-attr]
    updated_noms = tuple(
        replace(r, status=NominationStatus.REJECTED, reason=why) if r.nomination_id == nid else r
        for r in state.nominations
    )

    assert state.quantities is not None
    new_ledger = state.quantities
    if was_active:
        new_ledger = (
            new_ledger.with_stage(QuantityStage.CONFIRMED, None)
            .with_stage(QuantityStage.SCHEDULED, None)
        )

    new_state = replace(state, quantities=new_ledger, nominations=updated_noms)

    obs = ObservedEvent(
        event_id=f"EVT:NOM_REJ:{nid}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.NOMINATION,
        status=LifecycleEventStatus.FAILED,
        occurred_at=at,
        source_id=src,
        evidence_reference=evidence_reference,
        payload={
            "nomination_event_kind": NominationEventKind.NOMINATION_REJECTION.value,
            "nomination_id": str(nid),
            "reason": why,
            "rejecting_party_id": rejecting_party_id,
        },
    )
    return NominationActionResult(state=new_state, event=obs.to_lifecycle_event())
