"""Observation state tracking across seven orthogonal informational dimensions (Section 35).

Tracks availability, acceptance, finality, revision, completeness, provenance,
and contractual eligibility of required observations without duplicating
instrument Lifecycle state.
"""

from __future__ import annotations

from .completeness import CompletenessAssessment, evaluate_completeness
from .enums import (
    AcceptanceState,
    AvailabilityState,
    CompletenessState,
    ContractualEligibilityState,
    FinalityState,
    ProvenanceState,
    RevisionState,
    StateTransitionKind,
    availability_from_observation,
    finality_from_observation_status,
    provenance_from_observation_origin,
)
from .fixing_state import FixingSeriesState, build_fixing_state, entry_to_state_item
from .observation_state import (
    SingleObservationState,
    build_observation_state,
    transition_observation_state,
)
from .path_state import PathObservationState, build_path_state
from .pending_state import PendingObservationState, extract_pending_state
from .realised_state import RealisedObservationState, extract_realised_state
from .revision_state import (
    ObservationRevisionState,
    RevisionHistoryEntry,
    create_original_revision_state,
    record_observation_revision,
)
from .snapshots import (
    ObservationStateSnapshot,
    ObservationStateSnapshotDiff,
    RequirementStateChange,
    create_state_snapshot,
    diff_state_snapshots,
)
from .transitions import (
    ObservationStateTransition,
    ObservationStateTransitionError,
    apply_state_transition,
    validate_state_transition,
)
from .types import ObservationStateVector, StateRequirementItem, StateScope
from .validation import (
    StateValidationIssue,
    StateValidationReport,
    validate_fixing_state,
    validate_observation_state,
    validate_path_state,
    validate_revision_state,
    validate_state_snapshot,
    validate_state_vector,
)

__all__ = (
    # Enums & projection helpers (Section 35.1)
    "AvailabilityState",
    "AcceptanceState",
    "FinalityState",
    "RevisionState",
    "CompletenessState",
    "ProvenanceState",
    "ContractualEligibilityState",
    "StateTransitionKind",
    "availability_from_observation",
    "finality_from_observation_status",
    "provenance_from_observation_origin",
    # Core types
    "StateScope",
    "ObservationStateVector",
    "StateRequirementItem",
    # Completeness
    "CompletenessAssessment",
    "evaluate_completeness",
    # Single observation state
    "SingleObservationState",
    "build_observation_state",
    "transition_observation_state",
    # Fixing & path projections
    "FixingSeriesState",
    "entry_to_state_item",
    "build_fixing_state",
    "PathObservationState",
    "build_path_state",
    # Realised, pending & revision views
    "RealisedObservationState",
    "extract_realised_state",
    "PendingObservationState",
    "extract_pending_state",
    "RevisionHistoryEntry",
    "ObservationRevisionState",
    "create_original_revision_state",
    "record_observation_revision",
    # Transitions
    "ObservationStateTransitionError",
    "ObservationStateTransition",
    "validate_state_transition",
    "apply_state_transition",
    # Snapshots & diffs
    "ObservationStateSnapshot",
    "RequirementStateChange",
    "ObservationStateSnapshotDiff",
    "create_state_snapshot",
    "diff_state_snapshots",
    # Validation
    "StateValidationIssue",
    "StateValidationReport",
    "validate_state_vector",
    "validate_observation_state",
    "validate_fixing_state",
    "validate_path_state",
    "validate_revision_state",
    "validate_state_snapshot",
)
