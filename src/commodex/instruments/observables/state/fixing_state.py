"""Fixing-series observation state projection (Section 35)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, time, timezone
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import ObservationStatus
from ..fixings.enums import FixingClassification, FixingCompletenessStatus
from ..fixings.fixing_progress import FixingProgress, get_fixing_progress
from ..fixings.fixing_series import FixingSeries, ResolvedFixingEntry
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
    provenance_from_observation_origin,
)
from .types import ObservationStateVector, StateRequirementItem, _freeze_meta, _req_utc

__all__ = (
    "FixingSeriesState",
    "entry_to_state_item",
    "build_fixing_state",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class FixingSeriesState:
    """Informational observation state of a resolved :class:`FixingSeries`.

    Bridges Section 30 fixings to the Section 35 seven-dimensional state model
    without assuming Lifecycle settlement or pricing progression.
    """

    state_id: str
    series_id: str
    observable_reference: str
    as_of: datetime
    items: tuple[StateRequirementItem, ...]
    completeness: CompletenessAssessment
    aggregate_state: ObservationStateVector
    fixing_progress: FixingProgress
    fixing_completeness_status: FixingCompletenessStatus
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "state_id", _text(self.state_id, "state_id"))
        object.__setattr__(self, "series_id", _text(self.series_id, "series_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        object.__setattr__(self, "as_of", _req_utc(self.as_of, "as_of"))
        items = tuple(self.items)
        for it in items:
            if not isinstance(it, StateRequirementItem):
                raise TypeError("All items must be StateRequirementItem instances")
        object.__setattr__(self, "items", items)
        if not isinstance(self.completeness, CompletenessAssessment):
            raise TypeError("completeness must be a CompletenessAssessment")
        if not isinstance(self.aggregate_state, ObservationStateVector):
            raise TypeError("aggregate_state must be an ObservationStateVector")
        if not isinstance(self.fixing_progress, FixingProgress):
            raise TypeError("fixing_progress must be a FixingProgress")
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


def entry_to_state_item(entry: ResolvedFixingEntry) -> StateRequirementItem:
    """Project one :class:`ResolvedFixingEntry` onto a 7-dimensional :class:`StateRequirementItem`."""
    if not isinstance(entry, ResolvedFixingEntry):
        raise TypeError("entry must be a ResolvedFixingEntry")

    req = entry.requirement
    cls = entry.classification
    rec = entry.accepted_record

    if entry.is_accepted and rec is not None:
        av = AvailabilityState.AVAILABLE
        acc = AcceptanceState.ACCEPTED
        fin = (
            finality_from_observation_status(rec.status)
            if rec.status is not ObservationStatus.WITHDRAWN
            else FinalityState.PRELIMINARY
        )
        rev = (
            RevisionState.CORRECTED
            if (cls is FixingClassification.CORRECTED or rec.revision > 0 or rec.supersedes_fixing_id is not None)
            else RevisionState.ORIGINAL
        )
        prov = provenance_from_observation_origin(rec.origin)
        elig = ContractualEligibilityState.ELIGIBLE
        comp = CompletenessState.COMPLETE
        obs_id: str | None = rec.fixing_id
    elif entry.is_rejected:
        av = AvailabilityState.AVAILABLE if entry.rejected_candidates else AvailabilityState.MISSING
        acc = AcceptanceState.REJECTED
        fin = None
        rev = RevisionState.ORIGINAL
        prov = (
            provenance_from_observation_origin(entry.rejected_candidates[0].record.origin)
            if entry.rejected_candidates
            else None
        )
        elig = ContractualEligibilityState.INELIGIBLE
        comp = CompletenessState.EMPTY
        obs_id = entry.rejected_candidates[0].record.fixing_id if entry.rejected_candidates else None
    elif entry.is_missing:
        av = AvailabilityState.MISSING
        acc = AcceptanceState.UNVALIDATED
        fin = None
        rev = RevisionState.ORIGINAL
        prov = None
        elig = ContractualEligibilityState.UNRESOLVED
        comp = CompletenessState.EMPTY
        obs_id = None
    else:
        # PENDING or EXPECTED
        av = AvailabilityState.PENDING
        acc = AcceptanceState.UNVALIDATED
        fin = None
        rev = RevisionState.ORIGINAL
        prov = None
        elig = ContractualEligibilityState.UNRESOLVED
        comp = CompletenessState.EMPTY
        obs_id = None

    vec = ObservationStateVector(
        availability=av,
        acceptance=acc,
        finality=fin,
        revision=rev,
        completeness=comp,
        provenance=prov,
        contractual_eligibility=elig,
    )
    ref_date = req.observation_key.observation_date
    if ref_date is None and req.observation_key.instant is not None:
        ref_date = req.observation_key.instant.date()
    return StateRequirementItem(
        requirement_id=req.requirement_id,
        observable_reference=req.observable_reference,
        state=vec,
        observation_id=obs_id,
        reference_date=ref_date,
        due_at=req.expected_available_at,
        weight=req.weight,
        metadata={"fixing_classification": cls.value},
    )


def _as_of_to_utc(as_of: date | datetime | UTCTimestamp) -> datetime:
    if isinstance(as_of, UTCTimestamp):
        return as_of.value
    if isinstance(as_of, datetime):
        return UTCTimestamp(as_of).value
    if type(as_of) is date:
        return datetime.combine(as_of, time(23, 59, 59), tzinfo=timezone.utc)
    raise TypeError("as_of must be a date, aware datetime, or UTCTimestamp")


def build_fixing_state(
    series: FixingSeries,
    *,
    state_id: str | None = None,
    as_of: datetime | UTCTimestamp | None = None,
    require_final: bool = False,
    metadata: Mapping[str, Any] | None = None,
) -> FixingSeriesState:
    """Build a :class:`FixingSeriesState` from a resolved :class:`FixingSeries`."""
    if not isinstance(series, FixingSeries):
        raise TypeError("series must be a FixingSeries")

    items = tuple(entry_to_state_item(e) for e in series.entries)
    comp = evaluate_completeness(items, require_final=require_final, require_realised_provenance=True)
    progress = get_fixing_progress(series)
    ts = _req_utc(as_of, "as_of") if as_of is not None else _as_of_to_utc(series.as_of)

    # Aggregate 7-dimension summary vector
    if comp.total_required == 0:
        agg_av = AvailabilityState.PENDING
        agg_acc = AcceptanceState.UNVALIDATED
        agg_fin: FinalityState | None = None
        agg_elig = ContractualEligibilityState.UNRESOLVED
    elif comp.available_count == comp.total_required:
        agg_av = AvailabilityState.AVAILABLE
        agg_acc = (
            AcceptanceState.ACCEPTED
            if comp.accepted_count == comp.total_required
            else (AcceptanceState.REJECTED if comp.rejected_count > 0 else AcceptanceState.UNVALIDATED)
        )
        if comp.final_count == comp.total_required:
            agg_fin = FinalityState.FINAL
        elif comp.provisional_count > 0 and comp.preliminary_count == 0:
            agg_fin = FinalityState.PROVISIONAL
        elif comp.preliminary_count > 0 or comp.provisional_count > 0:
            agg_fin = FinalityState.PRELIMINARY
        else:
            agg_fin = None
        agg_elig = (
            ContractualEligibilityState.ELIGIBLE
            if comp.eligible_count == comp.total_required
            else (
                ContractualEligibilityState.INELIGIBLE
                if comp.ineligible_count > 0
                else ContractualEligibilityState.UNRESOLVED
            )
        )
    elif comp.missing_count > 0:
        agg_av = AvailabilityState.MISSING
        agg_acc = AcceptanceState.REJECTED if comp.rejected_count > 0 else AcceptanceState.UNVALIDATED
        agg_fin = FinalityState.PRELIMINARY if comp.accepted_count > 0 else None
        agg_elig = (
            ContractualEligibilityState.INELIGIBLE
            if comp.ineligible_count > 0
            else ContractualEligibilityState.UNRESOLVED
        )
    else:
        agg_av = AvailabilityState.PENDING
        agg_acc = AcceptanceState.REJECTED if comp.rejected_count > 0 else AcceptanceState.UNVALIDATED
        agg_fin = FinalityState.PRELIMINARY if comp.accepted_count > 0 else None
        agg_elig = ContractualEligibilityState.UNRESOLVED

    agg_rev = RevisionState.CORRECTED if comp.corrected_count > 0 else RevisionState.ORIGINAL
    agg_prov = (
        ProvenanceState.OBSERVED
        if comp.realised_provenance_count > 0 and comp.non_realised_provenance_count == 0
        else (ProvenanceState.ESTIMATED if comp.non_realised_provenance_count > 0 else None)
    )

    agg_vec = ObservationStateVector(
        availability=agg_av,
        acceptance=agg_acc,
        finality=agg_fin,
        revision=agg_rev,
        completeness=comp.completeness,
        provenance=agg_prov,
        contractual_eligibility=agg_elig,
    )

    return FixingSeriesState(
        state_id=state_id or f"fixing-state:{series.series_id}",
        series_id=series.series_id,
        observable_reference=series.observable_reference,
        as_of=ts,
        items=items,
        completeness=comp,
        aggregate_state=agg_vec,
        fixing_progress=progress,
        fixing_completeness_status=progress.completeness_status,
        metadata=metadata or {},
    )
