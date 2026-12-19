"""Validated immutable transitions across observation state dimensions (Section 35)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from .enums import (
    AcceptanceState,
    AvailabilityState,
    ContractualEligibilityState,
    FinalityState,
    ProvenanceState,
    RevisionState,
    StateTransitionKind,
)
from .types import ObservationStateVector, _freeze_meta, _opt_text, _req_utc

__all__ = (
    "ObservationStateTransitionError",
    "ObservationStateTransition",
    "validate_state_transition",
    "apply_state_transition",
)

_FINALITY_ORDER = {
    FinalityState.PRELIMINARY: 0,
    FinalityState.PROVISIONAL: 1,
    FinalityState.FINAL: 2,
}

_FIELD_TO_KIND = {
    "availability": StateTransitionKind.AVAILABILITY_CHANGE,
    "acceptance": StateTransitionKind.ACCEPTANCE_CHANGE,
    "finality": StateTransitionKind.FINALITY_CHANGE,
    "revision": StateTransitionKind.REVISION_CHANGE,
    "completeness": StateTransitionKind.COMPLETENESS_CHANGE,
    "provenance": StateTransitionKind.PROVENANCE_CHANGE,
    "contractual_eligibility": StateTransitionKind.ELIGIBILITY_CHANGE,
}


class ObservationStateTransitionError(ValueError):
    """Raised when an attempted observation state transition violates informational invariants."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationStateTransition:
    """Immutable audit record of a state transition on an observation requirement."""

    transition_id: str
    target_id: str
    before: ObservationStateVector
    after: ObservationStateVector
    changed_dimensions: tuple[str, ...]
    transition_kind: StateTransitionKind
    transitioned_at: datetime
    reason: str
    actor: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "transition_id", _text(self.transition_id, "transition_id"))
        object.__setattr__(self, "target_id", _text(self.target_id, "target_id"))
        if not isinstance(self.before, ObservationStateVector):
            raise TypeError("before must be an ObservationStateVector")
        if not isinstance(self.after, ObservationStateVector):
            raise TypeError("after must be an ObservationStateVector")
        object.__setattr__(self, "changed_dimensions", tuple(self.changed_dimensions))
        if not isinstance(self.transition_kind, StateTransitionKind):
            object.__setattr__(self, "transition_kind", StateTransitionKind(str(self.transition_kind)))
        object.__setattr__(self, "transitioned_at", _req_utc(self.transitioned_at, "transitioned_at"))
        object.__setattr__(self, "reason", _text(self.reason, "reason"))
        object.__setattr__(self, "actor", _opt_text(self.actor, "actor"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


def _changed_fields(before: ObservationStateVector, after: ObservationStateVector) -> tuple[str, ...]:
    fields = (
        "availability",
        "acceptance",
        "finality",
        "revision",
        "completeness",
        "provenance",
        "contractual_eligibility",
    )
    return tuple(f for f in fields if getattr(before, f) != getattr(after, f))


def validate_state_transition(
    before: ObservationStateVector,
    after: ObservationStateVector,
) -> tuple[str, ...]:
    """Validate that moving from ``before`` to ``after`` preserves informational integrity.

    Returns a tuple of violation descriptions (empty when valid).
    """
    if not isinstance(before, ObservationStateVector) or not isinstance(after, ObservationStateVector):
        raise TypeError("before and after must be ObservationStateVector instances")

    violations: list[str] = []

    # 1. SUPERSEDED is terminal for a record's revision lineage.
    if before.revision is RevisionState.SUPERSEDED and after.revision is not RevisionState.SUPERSEDED:
        violations.append("Cannot revert a SUPERSEDED observation back to active revision state")

    # 2. Cannot accept an unavailable observation.
    if after.availability is not AvailabilityState.AVAILABLE and after.acceptance is AcceptanceState.ACCEPTED:
        violations.append("Cannot transition to ACCEPTED while availability is not AVAILABLE")

    # 3. Cannot mark a REJECTED observation as contractually ELIGIBLE.
    if (
        after.acceptance is AcceptanceState.REJECTED
        and after.contractual_eligibility is ContractualEligibilityState.ELIGIBLE
    ):
        violations.append("REJECTED observation cannot simultaneously be contractually ELIGIBLE")

    # 4. Finality cannot silently regress without a revision event (CORRECTED/SUPERSEDED).
    if (
        before.finality is not None
        and after.finality is not None
        and _FINALITY_ORDER[after.finality] < _FINALITY_ORDER[before.finality]
        and after.revision is before.revision
    ):
        violations.append(
            f"Finality cannot regress from {before.finality.value} to {after.finality.value} "
            "without a revision transition"
        )

    # 5. Non-realised provenance (ESTIMATED / SIMULATED) cannot mutate into OBSERVED in-place.
    if (
        before.provenance in (ProvenanceState.ESTIMATED, ProvenanceState.SIMULATED)
        and after.provenance is ProvenanceState.OBSERVED
    ):
        violations.append(
            f"Cannot mutate provenance in-place from {before.provenance.value} to OBSERVED; "
            "record a distinct observed record or supersede"
        )

    # 6. Revision ORIGINAL -> SUPERSEDED or CORRECTED is permitted; CORRECTED -> ORIGINAL is not.
    if before.revision is RevisionState.CORRECTED and after.revision is RevisionState.ORIGINAL:
        violations.append("Cannot regress revision state from CORRECTED back to ORIGINAL")

    return tuple(violations)


def apply_state_transition(
    *,
    transition_id: str,
    target_id: str,
    before: ObservationStateVector,
    after: ObservationStateVector,
    transitioned_at: datetime | UTCTimestamp,
    reason: str,
    actor: str | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> ObservationStateTransition:
    """Validate and construct an immutable :class:`ObservationStateTransition`."""
    violations = validate_state_transition(before, after)
    if violations:
        raise ObservationStateTransitionError("; ".join(violations))

    changed = _changed_fields(before, after)
    if not changed:
        raise ObservationStateTransitionError("Transition must modify at least one state dimension")

    kind = _FIELD_TO_KIND[changed[0]] if len(changed) == 1 else StateTransitionKind.COMPOSITE_UPDATE
    return ObservationStateTransition(
        transition_id=transition_id,
        target_id=target_id,
        before=before,
        after=after,
        changed_dimensions=changed,
        transition_kind=kind,
        transitioned_at=transitioned_at,
        reason=reason,
        actor=actor,
        metadata=metadata or {},
    )
