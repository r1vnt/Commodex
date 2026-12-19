"""Cross-dimensional consistency validation for observation states and snapshots (Section 35)."""

from __future__ import annotations

from dataclasses import dataclass

from .enums import (
    AcceptanceState,
    AvailabilityState,
    CompletenessState,
    ContractualEligibilityState,
    ProvenanceState,
    RevisionState,
)
from .fixing_state import FixingSeriesState
from .observation_state import SingleObservationState
from .path_state import PathObservationState
from .revision_state import ObservationRevisionState
from .snapshots import ObservationStateSnapshot
from .types import ObservationStateVector

__all__ = (
    "StateValidationIssue",
    "StateValidationReport",
    "validate_state_vector",
    "validate_observation_state",
    "validate_fixing_state",
    "validate_path_state",
    "validate_revision_state",
    "validate_state_snapshot",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class StateValidationIssue:
    """Single validation issue found while inspecting an observation state object."""

    code: str
    message: str
    severity: str = "error"
    subject_id: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class StateValidationReport:
    """Structured validation outcome for an observation state model."""

    is_valid: bool
    issues: tuple[StateValidationIssue, ...]

    @property
    def errors(self) -> tuple[StateValidationIssue, ...]:
        return tuple(i for i in self.issues if i.severity == "error")

    @property
    def warnings(self) -> tuple[StateValidationIssue, ...]:
        return tuple(i for i in self.issues if i.severity == "warning")


def _check_vector(
    vec: ObservationStateVector,
    *,
    subject_id: str | None = None,
    allow_non_realised_eligible: bool = False,
) -> list[StateValidationIssue]:
    issues: list[StateValidationIssue] = []

    if vec.availability is not AvailabilityState.AVAILABLE and vec.acceptance is AcceptanceState.ACCEPTED:
        issues.append(
            StateValidationIssue(
                code="UNAVAILABLE_ACCEPTED",
                message="An observation cannot be ACCEPTED while availability is PENDING or MISSING",
                subject_id=subject_id,
            )
        )

    if (
        vec.acceptance is AcceptanceState.REJECTED
        and vec.contractual_eligibility is ContractualEligibilityState.ELIGIBLE
    ):
        issues.append(
            StateValidationIssue(
                code="REJECTED_ELIGIBLE",
                message="A REJECTED observation cannot simultaneously be contractually ELIGIBLE",
                subject_id=subject_id,
            )
        )

    if (
        vec.availability is AvailabilityState.PENDING
        and vec.finality is not None
    ):
        issues.append(
            StateValidationIssue(
                code="PENDING_WITH_FINALITY",
                message="A PENDING observation should not carry a publication finality value",
                subject_id=subject_id,
            )
        )

    if (
        vec.revision is RevisionState.SUPERSEDED
        and vec.completeness is CompletenessState.COMPLETE
    ):
        issues.append(
            StateValidationIssue(
                code="SUPERSEDED_COMPLETE",
                message="A SUPERSEDED observation record cannot satisfy COMPLETE requirement state",
                subject_id=subject_id,
            )
        )

    if (
        not allow_non_realised_eligible
        and vec.provenance in (ProvenanceState.ESTIMATED, ProvenanceState.SIMULATED)
        and vec.contractual_eligibility is ContractualEligibilityState.ELIGIBLE
    ):
        issues.append(
            StateValidationIssue(
                code="NON_REALISED_CONTRACTUALLY_ELIGIBLE",
                message=(
                    f"Observation with {vec.provenance.value} provenance cannot be marked "
                    "contractually ELIGIBLE for realised settlement without explicit policy"
                ),
                subject_id=subject_id,
            )
        )

    if (
        vec.completeness is CompletenessState.COMPLETE
        and vec.availability is not AvailabilityState.AVAILABLE
    ):
        issues.append(
            StateValidationIssue(
                code="COMPLETE_WITHOUT_AVAILABILITY",
                message="State cannot be COMPLETE while availability is not AVAILABLE",
                subject_id=subject_id,
            )
        )

    return issues


def validate_state_vector(
    vec: ObservationStateVector,
    *,
    subject_id: str | None = None,
    allow_non_realised_eligible: bool = False,
) -> StateValidationReport:
    """Validate internal cross-dimension invariants of an :class:`ObservationStateVector`."""
    if not isinstance(vec, ObservationStateVector):
        raise TypeError("vec must be an ObservationStateVector")
    issues = _check_vector(
        vec,
        subject_id=subject_id,
        allow_non_realised_eligible=allow_non_realised_eligible,
    )
    return StateValidationReport(is_valid=not any(i.severity == "error" for i in issues), issues=tuple(issues))


def validate_observation_state(
    state: SingleObservationState,
    *,
    allow_non_realised_eligible: bool = False,
) -> StateValidationReport:
    """Validate a :class:`SingleObservationState` including rejection and revision metadata."""
    if not isinstance(state, SingleObservationState):
        raise TypeError("state must be a SingleObservationState")
    issues = _check_vector(
        state.state,
        subject_id=state.requirement_id,
        allow_non_realised_eligible=allow_non_realised_eligible,
    )

    if state.state.availability is AvailabilityState.AVAILABLE and state.observation_id is None:
        issues.append(
            StateValidationIssue(
                code="AVAILABLE_WITHOUT_OBSERVATION_ID",
                message="AVAILABLE observation state should reference an observation_id",
                severity="warning",
                subject_id=state.requirement_id,
            )
        )
    if state.state.acceptance is AcceptanceState.REJECTED and state.rejection_reason is None:
        issues.append(
            StateValidationIssue(
                code="REJECTED_WITHOUT_REASON",
                message="REJECTED observation state should include a rejection_reason",
                severity="warning",
                subject_id=state.requirement_id,
            )
        )
    if state.state.revision is RevisionState.CORRECTED and state.revision_number == 0:
        issues.append(
            StateValidationIssue(
                code="CORRECTED_ZERO_REVISION",
                message="CORRECTED observation state must have revision_number >= 1",
                subject_id=state.requirement_id,
            )
        )

    return StateValidationReport(is_valid=not any(i.severity == "error" for i in issues), issues=tuple(issues))


def validate_fixing_state(state: FixingSeriesState) -> StateValidationReport:
    """Validate all requirement items and aggregate consistency of a :class:`FixingSeriesState`."""
    if not isinstance(state, FixingSeriesState):
        raise TypeError("state must be a FixingSeriesState")
    issues: list[StateValidationIssue] = []
    for item in state.items:
        issues.extend(_check_vector(item.state, subject_id=item.requirement_id))
    issues.extend(_check_vector(state.aggregate_state, subject_id=state.series_id))
    return StateValidationReport(is_valid=not any(i.severity == "error" for i in issues), issues=tuple(issues))


def validate_path_state(state: PathObservationState) -> StateValidationReport:
    """Validate all items and epistemology invariants of a :class:`PathObservationState`."""
    if not isinstance(state, PathObservationState):
        raise TypeError("state must be a PathObservationState")
    issues: list[StateValidationIssue] = []
    for item in state.items:
        issues.extend(_check_vector(item.state, subject_id=item.requirement_id))
    issues.extend(_check_vector(state.aggregate_state, subject_id=state.path_id))
    return StateValidationReport(is_valid=not any(i.severity == "error" for i in issues), issues=tuple(issues))


def validate_revision_state(state: ObservationRevisionState) -> StateValidationReport:
    """Validate chronological and lineage integrity of an :class:`ObservationRevisionState`."""
    if not isinstance(state, ObservationRevisionState):
        raise TypeError("state must be an ObservationRevisionState")
    issues: list[StateValidationIssue] = []

    hist = state.history
    for idx, entry in enumerate(hist):
        if entry.revision_number != idx:
            issues.append(
                StateValidationIssue(
                    code="NON_CONTIGUOUS_REVISION_NUMBER",
                    message=f"Expected revision_number {idx}, got {entry.revision_number}",
                    subject_id=entry.observation_id,
                )
            )
        if idx < len(hist) - 1 and entry.revision_state is not RevisionState.SUPERSEDED:
            issues.append(
                StateValidationIssue(
                    code="PRIOR_REVISION_NOT_SUPERSEDED",
                    message="All non-final history entries must carry RevisionState.SUPERSEDED",
                    subject_id=entry.observation_id,
                )
            )
        if idx > 0 and entry.recorded_at < hist[idx - 1].recorded_at:
            issues.append(
                StateValidationIssue(
                    code="NON_MONOTONIC_REVISION_TIMESTAMP",
                    message="Revision history timestamps must be chronologically non-decreasing",
                    subject_id=entry.observation_id,
                )
            )

    if hist[-1].observation_id != state.active_observation_id:
        issues.append(
            StateValidationIssue(
                code="ACTIVE_ID_MISMATCH",
                message="active_observation_id must match the latest history entry",
                subject_id=state.requirement_id,
            )
        )

    return StateValidationReport(is_valid=not any(i.severity == "error" for i in issues), issues=tuple(issues))


def validate_state_snapshot(snapshot: ObservationStateSnapshot) -> StateValidationReport:
    """Validate an :class:`ObservationStateSnapshot` across all embedded states and items."""
    if not isinstance(snapshot, ObservationStateSnapshot):
        raise TypeError("snapshot must be an ObservationStateSnapshot")
    issues: list[StateValidationIssue] = []
    for item in snapshot.items:
        issues.extend(_check_vector(item.state, subject_id=item.requirement_id))
    for rev in snapshot.revision_states:
        issues.extend(validate_revision_state(rev).issues)
    return StateValidationReport(is_valid=not any(i.severity == "error" for i in issues), issues=tuple(issues))
