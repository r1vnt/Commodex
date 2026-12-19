"""Independent state dimension enumerations for observation state tracking (Section 35.1).

Observables tracks the informational state of required observations across seven
orthogonal dimensions without duplicating instrument Lifecycle state. Lifecycle
consumes these informational states to decide whether an instrument may proceed
to price determination, exercise, or settlement.
"""

from __future__ import annotations

from enum import StrEnum

from ..enums import ObservationAvailability, ObservationOrigin, ObservationStatus

__all__ = (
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
)


class AvailabilityState(StrEnum):
    """Whether a required observation is pending, available, or missing (Section 35.1)."""

    PENDING = "pending"
    AVAILABLE = "available"
    MISSING = "missing"


class AcceptanceState(StrEnum):
    """Validation and contractual acceptance outcome of an observation (Section 35.1)."""

    UNVALIDATED = "unvalidated"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class FinalityState(StrEnum):
    """Publication finality level of an available observation (Section 35.1)."""

    PRELIMINARY = "preliminary"
    PROVISIONAL = "provisional"
    FINAL = "final"


class RevisionState(StrEnum):
    """Revision lineage status of an observation record (Section 35.1)."""

    ORIGINAL = "original"
    CORRECTED = "corrected"
    SUPERSEDED = "superseded"


class CompletenessState(StrEnum):
    """Aggregate completeness of a required observation set or path (Section 35.1)."""

    EMPTY = "empty"
    PARTIAL = "partial"
    COMPLETE = "complete"


class ProvenanceState(StrEnum):
    """Informational origin of an observation value (Section 35.1)."""

    OBSERVED = "observed"
    ESTIMATED = "estimated"
    SIMULATED = "simulated"
    DERIVED = "derived"


class ContractualEligibilityState(StrEnum):
    """Whether an observation satisfies contractual eligibility rules (Section 35.1)."""

    ELIGIBLE = "eligible"
    INELIGIBLE = "ineligible"
    UNRESOLVED = "unresolved"


class StateTransitionKind(StrEnum):
    """Classification of an observation state transition."""

    AVAILABILITY_CHANGE = "availability_change"
    ACCEPTANCE_CHANGE = "acceptance_change"
    FINALITY_CHANGE = "finality_change"
    REVISION_CHANGE = "revision_change"
    COMPLETENESS_CHANGE = "completeness_change"
    PROVENANCE_CHANGE = "provenance_change"
    ELIGIBILITY_CHANGE = "eligibility_change"
    COMPOSITE_UPDATE = "composite_update"


def availability_from_observation(availability: ObservationAvailability | str) -> AvailabilityState:
    """Project an :class:`ObservationAvailability` onto :class:`AvailabilityState`."""
    av = (
        availability
        if isinstance(availability, ObservationAvailability)
        else ObservationAvailability(str(availability))
    )
    if av is ObservationAvailability.AVAILABLE:
        return AvailabilityState.AVAILABLE
    if av is ObservationAvailability.PENDING:
        return AvailabilityState.PENDING
    return AvailabilityState.MISSING


def finality_from_observation_status(status: ObservationStatus | str) -> FinalityState:
    """Project an :class:`ObservationStatus` onto :class:`FinalityState`.

    ``CORRECTED`` observations carry ``FINAL`` finality by default unless
    explicitly marked otherwise; ``WITHDRAWN`` cannot be treated as final and
    raises ``ValueError`` so callers explicitly handle withdrawal via
    availability/acceptance/revision dimensions.
    """
    st = status if isinstance(status, ObservationStatus) else ObservationStatus(str(status))
    if st is ObservationStatus.PRELIMINARY:
        return FinalityState.PRELIMINARY
    if st is ObservationStatus.PROVISIONAL:
        return FinalityState.PROVISIONAL
    if st in (ObservationStatus.FINAL, ObservationStatus.CORRECTED):
        return FinalityState.FINAL
    raise ValueError("ObservationStatus.WITHDRAWN has no active FinalityState; handle via availability/revision")


def provenance_from_observation_origin(origin: ObservationOrigin | str) -> ProvenanceState:
    """Project an :class:`ObservationOrigin` onto :class:`ProvenanceState`."""
    orig = origin if isinstance(origin, ObservationOrigin) else ObservationOrigin(str(origin))
    if orig in (ObservationOrigin.OBSERVED, ObservationOrigin.ASSESSED):
        return ProvenanceState.OBSERVED
    if orig in (ObservationOrigin.ESTIMATED, ObservationOrigin.FORECAST):
        return ProvenanceState.ESTIMATED
    if orig in (ObservationOrigin.SIMULATED, ObservationOrigin.SYNTHETIC):
        return ProvenanceState.SIMULATED
    return ProvenanceState.DERIVED
