"""Immutable, fingerprinted point-in-time observation state snapshots and diffs (Section 35)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from .completeness import CompletenessAssessment, evaluate_completeness
from .enums import CompletenessState
from .fixing_state import FixingSeriesState
from .observation_state import SingleObservationState
from .path_state import PathObservationState
from .pending_state import PendingObservationState, extract_pending_state
from .realised_state import RealisedObservationState, extract_realised_state
from .revision_state import ObservationRevisionState
from .types import (
    ObservationStateVector,
    StateRequirementItem,
    StateScope,
    _freeze_meta,
    _opt_text,
    _req_utc,
    _stable_fingerprint,
)

__all__ = (
    "ObservationStateSnapshot",
    "RequirementStateChange",
    "ObservationStateSnapshotDiff",
    "create_state_snapshot",
    "diff_state_snapshots",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationStateSnapshot:
    """Immutable point-in-time snapshot of an instrument's or component's observation state.

    Provides Lifecycle and downstream consumers with a deterministic, auditable
    summary of required observation completeness without duplicating Lifecycle state.
    """

    snapshot_id: str
    subject_reference: str
    scope: StateScope
    as_of: datetime
    items: tuple[StateRequirementItem, ...]
    completeness: CompletenessAssessment
    realised: RealisedObservationState
    pending: PendingObservationState
    single_states: tuple[SingleObservationState, ...] = ()
    fixing_states: tuple[FixingSeriesState, ...] = ()
    path_states: tuple[PathObservationState, ...] = ()
    revision_states: tuple[ObservationRevisionState, ...] = ()
    fingerprint: str = ""
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "snapshot_id", _text(self.snapshot_id, "snapshot_id"))
        object.__setattr__(self, "subject_reference", _text(self.subject_reference, "subject_reference"))
        sc = self.scope if isinstance(self.scope, StateScope) else StateScope(str(self.scope))
        object.__setattr__(self, "scope", sc)
        ts = _req_utc(self.as_of, "as_of")
        object.__setattr__(self, "as_of", ts)

        items = tuple(self.items)
        for it in items:
            if not isinstance(it, StateRequirementItem):
                raise TypeError("All items must be StateRequirementItem instances")
        object.__setattr__(self, "items", items)

        if not isinstance(self.completeness, CompletenessAssessment):
            raise TypeError("completeness must be a CompletenessAssessment")
        if not isinstance(self.realised, RealisedObservationState):
            raise TypeError("realised must be a RealisedObservationState")
        if not isinstance(self.pending, PendingObservationState):
            raise TypeError("pending must be a PendingObservationState")

        object.__setattr__(self, "single_states", tuple(self.single_states))
        object.__setattr__(self, "fixing_states", tuple(self.fixing_states))
        object.__setattr__(self, "path_states", tuple(self.path_states))
        object.__setattr__(self, "revision_states", tuple(self.revision_states))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

        fp = _opt_text(self.fingerprint, "fingerprint") if self.fingerprint else None
        if fp is None:
            payload = {
                "subject_reference": self.subject_reference,
                "scope": sc.value,
                "as_of": ts.isoformat(),
                "completeness": self.completeness.completeness.value,
                "items": [
                    {
                        "requirement_id": it.requirement_id,
                        "observable_reference": it.observable_reference,
                        "observation_id": it.observation_id,
                        "weight": str(it.weight),
                        "state": it.state.to_dict(),
                    }
                    for it in sorted(items, key=lambda x: x.requirement_id)
                ],
                "post_final_revisions": sorted(
                    r.requirement_id for r in self.revision_states if r.post_final_revision_occurred
                ),
            }
            fp = _stable_fingerprint(payload)
        object.__setattr__(self, "fingerprint", fp)

    @property
    def has_post_final_revisions(self) -> bool:
        return any(r.post_final_revision_occurred for r in self.revision_states)

    @property
    def is_complete(self) -> bool:
        return self.completeness.completeness is CompletenessState.COMPLETE


@dataclass(frozen=True, slots=True, kw_only=True)
class RequirementStateChange:
    """Point-in-time diff for a single requirement across two snapshots."""

    requirement_id: str
    before: ObservationStateVector | None
    after: ObservationStateVector | None
    changed_dimensions: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationStateSnapshotDiff:
    """Structured difference between an earlier and a later :class:`ObservationStateSnapshot`."""

    earlier_snapshot_id: str
    later_snapshot_id: str
    earlier_as_of: datetime
    later_as_of: datetime
    added_requirements: tuple[str, ...]
    removed_requirements: tuple[str, ...]
    changed_requirements: tuple[RequirementStateChange, ...]
    completeness_before: CompletenessState
    completeness_after: CompletenessState
    newly_final_requirements: tuple[str, ...]

    @property
    def has_changes(self) -> bool:
        return bool(
            self.added_requirements
            or self.removed_requirements
            or self.changed_requirements
            or self.completeness_before != self.completeness_after
        )


def create_state_snapshot(
    *,
    snapshot_id: str,
    subject_reference: str,
    as_of: datetime | UTCTimestamp,
    scope: StateScope | str = StateScope.INSTRUMENT_REQUIREMENTS,
    items: Sequence[StateRequirementItem] = (),
    single_states: Sequence[SingleObservationState] = (),
    fixing_states: Sequence[FixingSeriesState] = (),
    path_states: Sequence[PathObservationState] = (),
    revision_states: Sequence[ObservationRevisionState] = (),
    require_final: bool = False,
    require_realised_provenance: bool = True,
    metadata: Mapping[str, Any] | None = None,
) -> ObservationStateSnapshot:
    """Assemble an immutable, fingerprinted :class:`ObservationStateSnapshot`."""
    ts = _req_utc(as_of, "as_of")
    collected: list[StateRequirementItem] = list(items)
    for ss in single_states:
        if not isinstance(ss, SingleObservationState):
            raise TypeError("All single_states must be SingleObservationState instances")
        collected.append(ss.to_requirement_item())
    for fs in fixing_states:
        if not isinstance(fs, FixingSeriesState):
            raise TypeError("All fixing_states must be FixingSeriesState instances")
        collected.extend(fs.items)
    for ps in path_states:
        if not isinstance(ps, PathObservationState):
            raise TypeError("All path_states must be PathObservationState instances")
        collected.extend(ps.items)

    seen_ids: set[str] = set()
    for it in collected:
        if it.requirement_id in seen_ids:
            raise ValueError(f"Duplicate requirement_id {it.requirement_id!r} in snapshot")
        seen_ids.add(it.requirement_id)

    item_tuple = tuple(collected)
    comp = evaluate_completeness(
        item_tuple,
        require_final=require_final,
        require_realised_provenance=require_realised_provenance,
    )
    realised = extract_realised_state(item_tuple, as_of=ts)
    pending = extract_pending_state(item_tuple, as_of=ts)

    return ObservationStateSnapshot(
        snapshot_id=snapshot_id,
        subject_reference=subject_reference,
        scope=scope,
        as_of=ts,
        items=item_tuple,
        completeness=comp,
        realised=realised,
        pending=pending,
        single_states=tuple(single_states),
        fixing_states=tuple(fixing_states),
        path_states=tuple(path_states),
        revision_states=tuple(revision_states),
        metadata=metadata or {},
    )


def diff_state_snapshots(
    earlier: ObservationStateSnapshot,
    later: ObservationStateSnapshot,
) -> ObservationStateSnapshotDiff:
    """Compare ``earlier`` and ``later`` snapshots across all requirements and dimensions."""
    if not isinstance(earlier, ObservationStateSnapshot) or not isinstance(later, ObservationStateSnapshot):
        raise TypeError("earlier and later must be ObservationStateSnapshot instances")

    earlier_map = {it.requirement_id: it.state for it in earlier.items}
    later_map = {it.requirement_id: it.state for it in later.items}

    added = tuple(sorted(set(later_map) - set(earlier_map)))
    removed = tuple(sorted(set(earlier_map) - set(later_map)))
    fields = (
        "availability",
        "acceptance",
        "finality",
        "revision",
        "completeness",
        "provenance",
        "contractual_eligibility",
    )

    changes: list[RequirementStateChange] = []
    newly_final: list[str] = []

    for req_id in sorted(set(earlier_map) & set(later_map)):
        b = earlier_map[req_id]
        a = later_map[req_id]
        diff_dims = tuple(f for f in fields if getattr(b, f) != getattr(a, f))
        if diff_dims:
            changes.append(
                RequirementStateChange(
                    requirement_id=req_id,
                    before=b,
                    after=a,
                    changed_dimensions=diff_dims,
                )
            )
            if not b.is_contractually_ready_final and a.is_contractually_ready_final:
                newly_final.append(req_id)

    for req_id in added:
        if later_map[req_id].is_contractually_ready_final:
            newly_final.append(req_id)

    return ObservationStateSnapshotDiff(
        earlier_snapshot_id=earlier.snapshot_id,
        later_snapshot_id=later.snapshot_id,
        earlier_as_of=earlier.as_of,
        later_as_of=later.as_of,
        added_requirements=added,
        removed_requirements=removed,
        changed_requirements=tuple(changes),
        completeness_before=earlier.completeness.completeness,
        completeness_after=later.completeness.completeness,
        newly_final_requirements=tuple(sorted(newly_final)),
    )
