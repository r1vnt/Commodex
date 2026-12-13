"""Contract termination, surviving performance and immutable lifecycle evidence."""

from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal
from enum import StrEnum

from ....core.conventions.settlement.types import CashObligation, PhysicalObligation
from ...specifications.identifiers import ContractId, InstrumentId, _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from ..obligations.types import ObligationState
from ..types import LifecycleEvent, TemporalPoint, _temporal_point

Obligation = CashObligation | PhysicalObligation


class TerminationEventKind(StrEnum):
    NATURAL = "natural"
    EARLY = "early"
    MUTUAL = "mutual"
    PARTIAL = "partial"
    CANCELLATION = "cancellation"
    DEFAULT = "default"
    AUTOMATIC = "automatic"
    CLOSE_OUT = "close_out"
    REPLACEMENT = "replacement"
    DISCHARGE = "discharge"
    COMPLETION = "completion"
    ARCHIVAL = "archival"


class TerminationStatus(StrEnum):
    ACTIVE = "active"
    PARTIALLY_TERMINATED = "partially_terminated"
    TERMINATED = "terminated"
    COMPLETED = "completed"
    ARCHIVED = "archived"


@dataclass(frozen=True, slots=True, kw_only=True)
class TerminationRecord:
    record_id: str
    kind: TerminationEventKind
    occurred_at: TemporalPoint
    source_id: str
    evidence_reference: str | None = None
    fraction: Decimal | None = None
    replacement_contract_id: ContractId | None = None
    obligation_ids: tuple[str, ...] = ()
    crystallised_obligations: tuple[Obligation, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "kind", TerminationEventKind(self.kind))
        for key in ("record_id", "source_id", "evidence_reference"):
            if key != "evidence_reference" or self.evidence_reference is not None:
                object.__setattr__(self, key, _text(getattr(self, key), key))
        at = _temporal_point(self.occurred_at, "occurred_at")
        if at is None:
            raise ValueError("Termination events require an occurrence date or timestamp")
        object.__setattr__(self, "occurred_at", at)
        if self.fraction is not None:
            if isinstance(self.fraction, bool) or not isinstance(self.fraction, (Decimal, int)):
                raise TypeError("Expected an exact decimal fraction")
            fraction = Decimal(self.fraction)
            if not fraction.is_finite() or not 0 < fraction < 1:
                raise ValueError("Partial termination requires a fraction strictly between zero and one")
            object.__setattr__(self, "fraction", fraction)
        if self.replacement_contract_id is not None:
            object.__setattr__(self, "replacement_contract_id", ContractId(self.replacement_contract_id))
        if isinstance(self.obligation_ids, (str, bytes)):
            raise TypeError("Expected a collection of obligation IDs")
        ids = tuple(_text(key, "obligation_id") for key in self.obligation_ids)
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate obligation ID")
        object.__setattr__(self, "obligation_ids", ids)
        object.__setattr__(self, "crystallised_obligations", tuple(self.crystallised_obligations))


@dataclass(frozen=True, slots=True, kw_only=True)
class TerminationState:
    instrument_id: InstrumentId
    contract_id: ContractId
    contractual_end: TemporalPoint | None = None
    obligations: tuple[Obligation, ...] = ()
    records: tuple[TerminationRecord, ...] = ()
    linked_obligations: ObligationState | None = None

    def __post_init__(self):
        from .validation import validate_termination_state

        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "contract_id", ContractId(self.contract_id))
        object.__setattr__(self, "contractual_end", _temporal_point(self.contractual_end, "contractual_end"))
        object.__setattr__(self, "obligations", tuple(self.obligations))
        object.__setattr__(self, "records", tuple(self.records))
        validate_termination_state(self)

    @property
    def status(self) -> TerminationStatus:
        from .validation import _replay

        return _replay(self).status

    @property
    def remaining_fraction(self) -> Decimal:
        from .validation import _replay

        return _replay(self).remaining_fraction

    @property
    def residual_obligations(self) -> tuple[Obligation, ...]:
        from .validation import _replay

        return _replay(self).obligations

    @property
    def is_terminated(self) -> bool:
        return self.remaining_fraction == 0

    @property
    def is_complete(self) -> bool:
        return self.status in (TerminationStatus.COMPLETED, TerminationStatus.ARCHIVED)


@dataclass(frozen=True, slots=True)
class TerminationActionResult:
    state: TerminationState
    event: LifecycleEvent
    record: TerminationRecord


_EVENT_TYPES = {
    TerminationEventKind.NATURAL: LifecycleEventType.NATURAL_TERMINATION,
    TerminationEventKind.DEFAULT: LifecycleEventType.DEFAULT,
    TerminationEventKind.CANCELLATION: LifecycleEventType.CANCELLATION,
    TerminationEventKind.DISCHARGE: LifecycleEventType.DISCHARGE,
    TerminationEventKind.COMPLETION: LifecycleEventType.COMPLETION,
    TerminationEventKind.ARCHIVAL: LifecycleEventType.ARCHIVAL,
}


def _apply(state: TerminationState, kind: TerminationEventKind, **terms) -> TerminationActionResult:
    from .validation import _replay

    if not isinstance(state, TerminationState):
        raise TypeError("Expected TerminationState")
    record = TerminationRecord(kind=kind, **terms)
    updated = replace(state, records=(*state.records, record))
    progress = _replay(updated)
    completed = kind in (TerminationEventKind.DISCHARGE, TerminationEventKind.COMPLETION,
                         TerminationEventKind.ARCHIVAL)
    event = create_observed_event(
        instrument_id=state.instrument_id, event_id=f"TERM:{state.contract_id}:{record.record_id}",
        event_type=_EVENT_TYPES.get(kind, LifecycleEventType.EARLY_TERMINATION),
        status=LifecycleEventStatus.COMPLETED if completed else LifecycleEventStatus.OCCURRED,
        occurred_at=record.occurred_at, source_id=record.source_id,
        evidence_reference=record.evidence_reference,
        payload={
            "contract_id": str(state.contract_id), "record_id": record.record_id,
            "termination_event_kind": kind.value, "termination_status": progress.status.value,
            "fraction": record.fraction, "remaining_fraction": progress.remaining_fraction,
            "replacement_contract_id": record.replacement_contract_id,
            "obligation_ids": record.obligation_ids,
            "crystallised_obligation_ids": tuple(o.obligation_id for o in record.crystallised_obligations),
            "residual_obligation_ids": tuple(o.obligation_id for o in progress.obligations),
        },
    ).to_lifecycle_event()
    return TerminationActionResult(updated, event, record)
