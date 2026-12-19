"""Observation-path state projection (Section 35)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import ObservationStatus
from ..paths.coverage import PathCoverageReport, compute_path_coverage
from ..paths.types import ObservationPath, PathCategory, PathSamplingDensity
from .completeness import CompletenessAssessment, evaluate_completeness
from .enums import (
    AcceptanceState,
    AvailabilityState,
    CompletenessState,
    ContractualEligibilityState,
    FinalityState,
    ProvenanceState,
    RevisionState,
    finality_from_observation_status,
)
from .types import ObservationStateVector, StateRequirementItem, _freeze_meta, _req_utc

__all__ = (
    "PathObservationState",
    "build_path_state",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class PathObservationState:
    """Informational observation state of an :class:`ObservationPath`.

    Preserves path category epistemology: forecast/scenario/simulated paths never
    claim ``OBSERVED`` provenance or contractual eligibility for settled outcomes,
    and sparse sampling density never implies continuous-monitoring completeness.
    """

    state_id: str
    path_id: str
    observable_reference: str
    as_of: datetime
    path_category: PathCategory
    sampling_density: PathSamplingDensity
    coverage: PathCoverageReport
    items: tuple[StateRequirementItem, ...]
    completeness: CompletenessAssessment
    aggregate_state: ObservationStateVector
    supports_continuous_verification: bool
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "state_id", _text(self.state_id, "state_id"))
        object.__setattr__(self, "path_id", _text(self.path_id, "path_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        object.__setattr__(self, "as_of", _req_utc(self.as_of, "as_of"))
        if not isinstance(self.path_category, PathCategory):
            raise TypeError("path_category must be a PathCategory")
        if not isinstance(self.sampling_density, PathSamplingDensity):
            raise TypeError("sampling_density must be a PathSamplingDensity")
        if not isinstance(self.coverage, PathCoverageReport):
            raise TypeError("coverage must be a PathCoverageReport")
        items = tuple(self.items)
        for it in items:
            if not isinstance(it, StateRequirementItem):
                raise TypeError("All items must be StateRequirementItem instances")
        object.__setattr__(self, "items", items)
        if not isinstance(self.completeness, CompletenessAssessment):
            raise TypeError("completeness must be a CompletenessAssessment")
        if not isinstance(self.aggregate_state, ObservationStateVector):
            raise TypeError("aggregate_state must be an ObservationStateVector")
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


def _provenance_for_path(category: PathCategory, *, point_is_realised: bool) -> ProvenanceState:
    if category is PathCategory.FORECAST:
        return ProvenanceState.ESTIMATED
    if category in (PathCategory.SCENARIO, PathCategory.SIMULATED):
        return ProvenanceState.SIMULATED
    if point_is_realised:
        return ProvenanceState.OBSERVED
    return ProvenanceState.ESTIMATED


def build_path_state(
    path: ObservationPath,
    *,
    as_of: datetime | UTCTimestamp,
    expected_count: int | None = None,
    state_id: str | None = None,
    require_final: bool = False,
    metadata: Mapping[str, Any] | None = None,
) -> PathObservationState:
    """Build a :class:`PathObservationState` from an :class:`ObservationPath`."""
    if not isinstance(path, ObservationPath):
        raise TypeError("path must be an ObservationPath")
    ts = _req_utc(as_of, "as_of")
    cov = compute_path_coverage(path, expected_count=expected_count)

    is_realised_category = path.category in (
        PathCategory.REALISED,
        PathCategory.PARTIAL_REALISED,
        PathCategory.MULTI_UNDERLYING,
        PathCategory.SEGMENTED,
    )

    items: list[StateRequirementItem] = []
    for idx, pt in enumerate(path.points):
        prov = _provenance_for_path(path.category, point_is_realised=pt.is_realised)
        is_withdrawn = pt.status is ObservationStatus.WITHDRAWN
        fin = None if is_withdrawn else finality_from_observation_status(pt.status)
        rev = RevisionState.CORRECTED if pt.revision > 0 or pt.status is ObservationStatus.CORRECTED else RevisionState.ORIGINAL

        if is_withdrawn:
            av = AvailabilityState.MISSING
            acc = AcceptanceState.REJECTED
            elig = ContractualEligibilityState.INELIGIBLE
            comp = CompletenessState.EMPTY
        elif prov in (ProvenanceState.OBSERVED, ProvenanceState.DERIVED) and is_realised_category:
            av = AvailabilityState.AVAILABLE
            acc = AcceptanceState.ACCEPTED
            elig = ContractualEligibilityState.ELIGIBLE
            comp = CompletenessState.COMPLETE
        else:
            # Forecast, scenario, or simulated points are informational only, never contractually eligible realised settlement inputs.
            av = AvailabilityState.AVAILABLE
            acc = AcceptanceState.UNVALIDATED
            elig = ContractualEligibilityState.INELIGIBLE
            comp = CompletenessState.PARTIAL

        vec = ObservationStateVector(
            availability=av,
            acceptance=acc,
            finality=fin,
            revision=rev,
            completeness=comp,
            provenance=prov,
            contractual_eligibility=elig,
        )
        items.append(
            StateRequirementItem(
                requirement_id=f"{path.path_id}:pt:{idx}",
                observable_reference=path.observable_reference,
                state=vec,
                observation_id=pt.observation_id,
                reference_date=pt.timestamp.date(),
                metadata={"timestamp": pt.timestamp.isoformat()},
            )
        )

    # Represent remaining expected points as explicit PENDING items if expected_count exceeds observed points.
    if expected_count is not None and expected_count > len(path.points):
        for rem_idx in range(len(path.points), expected_count):
            pending_vec = ObservationStateVector(
                availability=AvailabilityState.PENDING,
                acceptance=AcceptanceState.UNVALIDATED,
                finality=None,
                revision=RevisionState.ORIGINAL,
                completeness=CompletenessState.EMPTY,
                provenance=None,
                contractual_eligibility=ContractualEligibilityState.UNRESOLVED,
            )
            items.append(
                StateRequirementItem(
                    requirement_id=f"{path.path_id}:pending:{rem_idx}",
                    observable_reference=path.observable_reference,
                    state=pending_vec,
                )
            )

    item_tuple = tuple(items)
    comp_assessment = evaluate_completeness(
        item_tuple,
        require_final=require_final,
        require_realised_provenance=True,
    )

    if len(path.points) == 0:
        agg_comp = CompletenessState.EMPTY
        agg_av = AvailabilityState.PENDING
    elif not is_realised_category:
        # Non-realised paths (forecast/scenario/simulated) are never contractually complete for realised settlement.
        agg_comp = CompletenessState.EMPTY
        agg_av = AvailabilityState.AVAILABLE
    elif path.is_complete and comp_assessment.is_complete:
        agg_comp = CompletenessState.COMPLETE
        agg_av = AvailabilityState.AVAILABLE
    elif comp_assessment.satisfied_count > 0:
        agg_comp = CompletenessState.PARTIAL
        agg_av = AvailabilityState.PENDING if comp_assessment.pending_count > 0 else AvailabilityState.AVAILABLE
    else:
        agg_comp = CompletenessState.EMPTY
        agg_av = AvailabilityState.MISSING if comp_assessment.missing_count > 0 else AvailabilityState.PENDING

    agg_prov = _provenance_for_path(
        path.category,
        point_is_realised=cov.realised_point_count > 0 and cov.non_realised_point_count == 0,
    )
    agg_acc = (
        AcceptanceState.ACCEPTED
        if agg_comp is CompletenessState.COMPLETE
        else (AcceptanceState.UNVALIDATED if is_realised_category else AcceptanceState.UNVALIDATED)
    )
    agg_fin: FinalityState | None = (
        FinalityState.FINAL
        if (comp_assessment.total_required > 0 and comp_assessment.final_count == comp_assessment.total_required)
        else (FinalityState.PRELIMINARY if comp_assessment.available_count > 0 else None)
    )
    agg_elig = (
        ContractualEligibilityState.ELIGIBLE
        if agg_comp is CompletenessState.COMPLETE
        else (
            ContractualEligibilityState.INELIGIBLE
            if not is_realised_category
            else ContractualEligibilityState.UNRESOLVED
        )
    )
    agg_rev = RevisionState.CORRECTED if comp_assessment.corrected_count > 0 else RevisionState.ORIGINAL

    agg_vec = ObservationStateVector(
        availability=agg_av,
        acceptance=agg_acc,
        finality=agg_fin,
        revision=agg_rev,
        completeness=agg_comp,
        provenance=agg_prov,
        contractual_eligibility=agg_elig,
    )

    supports_continuous = (
        path.sampling_density is PathSamplingDensity.CONTINUOUS_VERIFIED
        and is_realised_category
        and path.is_complete
    )

    return PathObservationState(
        state_id=state_id or f"path-state:{path.path_id}",
        path_id=path.path_id,
        observable_reference=path.observable_reference,
        as_of=ts,
        path_category=path.category,
        sampling_density=path.sampling_density,
        coverage=cov,
        items=item_tuple,
        completeness=comp_assessment,
        aggregate_state=agg_vec,
        supports_continuous_verification=supports_continuous,
        metadata=metadata or {},
    )
