"""Single observation state representation and transition helpers (Section 35)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import ObservationAvailability, ObservationOrigin, ObservationStatus
from .enums import (
    AcceptanceState,
    AvailabilityState,
    CompletenessState,
    ContractualEligibilityState,
    FinalityState,
    ProvenanceState,
    RevisionState,
    availability_from_observation,
    finality_from_observation_status,
    provenance_from_observation_origin,
)
from .transitions import ObservationStateTransition, apply_state_transition
from .types import (
    ObservationStateVector,
    StateRequirementItem,
    _freeze_meta,
    _opt_date,
    _opt_text,
    _opt_utc,
    _req_utc,
)

__all__ = (
    "SingleObservationState",
    "build_observation_state",
    "transition_observation_state",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SingleObservationState:
    """Informational state of a single required or received observation as of ``as_of``.

    Tracks only observation state dimensions; never encodes or mutates Lifecycle state.
    """

    state_id: str
    requirement_id: str
    observable_reference: str
    as_of: datetime
    state: ObservationStateVector
    observation_id: str | None = None
    reference_date: date | None = None
    due_at: datetime | None = None
    revision_number: int = 0
    supersedes_observation_id: str | None = None
    rejection_reason: str | None = None
    transitions: tuple[ObservationStateTransition, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "state_id", _text(self.state_id, "state_id"))
        object.__setattr__(self, "requirement_id", _text(self.requirement_id, "requirement_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        object.__setattr__(self, "as_of", _req_utc(self.as_of, "as_of"))
        if not isinstance(self.state, ObservationStateVector):
            raise TypeError("state must be an ObservationStateVector")
        object.__setattr__(self, "observation_id", _opt_text(self.observation_id, "observation_id"))
        object.__setattr__(self, "reference_date", _opt_date(self.reference_date, "reference_date"))
        object.__setattr__(self, "due_at", _opt_utc(self.due_at, "due_at"))
        if isinstance(self.revision_number, bool) or not isinstance(self.revision_number, int) or self.revision_number < 0:
            raise ValueError("revision_number must be a non-negative integer")
        object.__setattr__(
            self,
            "supersedes_observation_id",
            _opt_text(self.supersedes_observation_id, "supersedes_observation_id"),
        )
        object.__setattr__(self, "rejection_reason", _opt_text(self.rejection_reason, "rejection_reason"))
        trans = tuple(self.transitions)
        for tr in trans:
            if not isinstance(tr, ObservationStateTransition):
                raise TypeError("All transitions must be ObservationStateTransition instances")
        object.__setattr__(self, "transitions", trans)
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    def to_requirement_item(self) -> StateRequirementItem:
        return StateRequirementItem(
            requirement_id=self.requirement_id,
            observable_reference=self.observable_reference,
            state=self.state,
            observation_id=self.observation_id,
            reference_date=self.reference_date,
            due_at=self.due_at,
            metadata=self.metadata,
        )


def build_observation_state(
    *,
    state_id: str,
    requirement_id: str,
    observable_reference: str,
    as_of: datetime | UTCTimestamp,
    availability: AvailabilityState | ObservationAvailability | str,
    acceptance: AcceptanceState | str = AcceptanceState.UNVALIDATED,
    finality: FinalityState | ObservationStatus | str | None = None,
    revision: RevisionState | str = RevisionState.ORIGINAL,
    provenance: ProvenanceState | ObservationOrigin | str | None = None,
    contractual_eligibility: ContractualEligibilityState | str = ContractualEligibilityState.UNRESOLVED,
    observation_id: str | None = None,
    reference_date: date | None = None,
    due_at: datetime | UTCTimestamp | None = None,
    revision_number: int = 0,
    supersedes_observation_id: str | None = None,
    rejection_reason: str | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> SingleObservationState:
    """Construct a :class:`SingleObservationState`, mapping shared observable enums if supplied."""
    av = (
        availability_from_observation(availability)
        if isinstance(availability, ObservationAvailability)
        else (
            availability
            if isinstance(availability, AvailabilityState)
            else AvailabilityState(str(availability))
        )
    )
    acc = acceptance if isinstance(acceptance, AcceptanceState) else AcceptanceState(str(acceptance))

    if finality is None:
        fin: FinalityState | None = None
    elif isinstance(finality, ObservationStatus):
        fin = finality_from_observation_status(finality)
    elif isinstance(finality, FinalityState):
        fin = finality
    else:
        fin = FinalityState(str(finality))

    rev = revision if isinstance(revision, RevisionState) else RevisionState(str(revision))

    if provenance is None:
        prov: ProvenanceState | None = None
    elif isinstance(provenance, ObservationOrigin):
        prov = provenance_from_observation_origin(provenance)
    elif isinstance(provenance, ProvenanceState):
        prov = provenance
    else:
        prov = ProvenanceState(str(provenance))

    elig = (
        contractual_eligibility
        if isinstance(contractual_eligibility, ContractualEligibilityState)
        else ContractualEligibilityState(str(contractual_eligibility))
    )

    comp = (
        CompletenessState.COMPLETE
        if (
            av is AvailabilityState.AVAILABLE
            and acc is AcceptanceState.ACCEPTED
            and elig is ContractualEligibilityState.ELIGIBLE
            and rev is not RevisionState.SUPERSEDED
        )
        else (CompletenessState.PARTIAL if av is AvailabilityState.AVAILABLE else CompletenessState.EMPTY)
    )

    vec = ObservationStateVector(
        availability=av,
        acceptance=acc,
        finality=fin,
        revision=rev,
        completeness=comp,
        provenance=prov,
        contractual_eligibility=elig,
    )
    return SingleObservationState(
        state_id=state_id,
        requirement_id=requirement_id,
        observable_reference=observable_reference,
        as_of=as_of,
        state=vec,
        observation_id=observation_id,
        reference_date=reference_date,
        due_at=due_at,
        revision_number=revision_number,
        supersedes_observation_id=supersedes_observation_id,
        rejection_reason=rejection_reason,
        metadata=metadata or {},
    )


def transition_observation_state(
    current: SingleObservationState,
    *,
    transition_id: str,
    target_state: ObservationStateVector,
    transitioned_at: datetime | UTCTimestamp,
    reason: str,
    actor: str | None = None,
    observation_id: str | None = None,
    revision_number: int | None = None,
    supersedes_observation_id: str | None = None,
    rejection_reason: str | None = None,
) -> SingleObservationState:
    """Apply a validated transition to ``current``, returning a new immutable state with audit history."""
    if not isinstance(current, SingleObservationState):
        raise TypeError("current must be a SingleObservationState")
    tr = apply_state_transition(
        transition_id=transition_id,
        target_id=current.requirement_id,
        before=current.state,
        after=target_state,
        transitioned_at=transitioned_at,
        reason=reason,
        actor=actor,
    )
    return replace(
        current,
        as_of=tr.transitioned_at,
        state=target_state,
        observation_id=observation_id if observation_id is not None else current.observation_id,
        revision_number=revision_number if revision_number is not None else current.revision_number,
        supersedes_observation_id=(
            supersedes_observation_id
            if supersedes_observation_id is not None
            else current.supersedes_observation_id
        ),
        rejection_reason=rejection_reason if rejection_reason is not None else current.rejection_reason,
        transitions=current.transitions + (tr,),
    )
