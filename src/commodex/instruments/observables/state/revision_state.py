"""Revision lineage and correction state tracking for observations (Section 35)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from .enums import FinalityState, RevisionState
from .types import _freeze_meta, _opt_text, _req_utc

__all__ = (
    "RevisionHistoryEntry",
    "ObservationRevisionState",
    "create_original_revision_state",
    "record_observation_revision",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class RevisionHistoryEntry:
    """Immutable entry in an observation's revision chain (original -> corrected -> superseded)."""

    observation_id: str
    revision_number: int
    revision_state: RevisionState
    finality: FinalityState | None
    recorded_at: datetime
    supersedes_observation_id: str | None = None
    reason: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "observation_id", _text(self.observation_id, "observation_id"))
        if isinstance(self.revision_number, bool) or not isinstance(self.revision_number, int) or self.revision_number < 0:
            raise ValueError("revision_number must be a non-negative integer")
        rev = (
            self.revision_state
            if isinstance(self.revision_state, RevisionState)
            else RevisionState(str(self.revision_state))
        )
        object.__setattr__(self, "revision_state", rev)
        fin = (
            None
            if self.finality is None
            else (
                self.finality
                if isinstance(self.finality, FinalityState)
                else FinalityState(str(self.finality))
            )
        )
        object.__setattr__(self, "finality", fin)
        object.__setattr__(self, "recorded_at", _req_utc(self.recorded_at, "recorded_at"))
        object.__setattr__(
            self,
            "supersedes_observation_id",
            _opt_text(self.supersedes_observation_id, "supersedes_observation_id"),
        )
        object.__setattr__(self, "reason", _opt_text(self.reason, "reason"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationRevisionState:
    """Complete immutable revision state for a required observation slot.

    Tracks whether a prior ``FINAL`` observation was later revised so downstream
    Lifecycle consumers can detect ``post_final_revision_occurred`` without this
    package mutating Lifecycle directly.
    """

    requirement_id: str
    observable_reference: str
    active_observation_id: str
    active_revision_state: RevisionState
    active_revision_number: int
    history: tuple[RevisionHistoryEntry, ...]
    post_final_revision_occurred: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "requirement_id", _text(self.requirement_id, "requirement_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        object.__setattr__(self, "active_observation_id", _text(self.active_observation_id, "active_observation_id"))
        rev = (
            self.active_revision_state
            if isinstance(self.active_revision_state, RevisionState)
            else RevisionState(str(self.active_revision_state))
        )
        object.__setattr__(self, "active_revision_state", rev)
        if (
            isinstance(self.active_revision_number, bool)
            or not isinstance(self.active_revision_number, int)
            or self.active_revision_number < 0
        ):
            raise ValueError("active_revision_number must be a non-negative integer")
        hist = tuple(self.history)
        if not hist:
            raise ValueError("history must contain at least one RevisionHistoryEntry")
        for h in hist:
            if not isinstance(h, RevisionHistoryEntry):
                raise TypeError("All history entries must be RevisionHistoryEntry instances")
        object.__setattr__(self, "history", hist)

    @property
    def revision_count(self) -> int:
        return len(self.history) - 1

    @property
    def superseded_observation_ids(self) -> tuple[str, ...]:
        return tuple(
            e.observation_id for e in self.history if e.revision_state is RevisionState.SUPERSEDED
        )


def create_original_revision_state(
    *,
    requirement_id: str,
    observable_reference: str,
    observation_id: str,
    finality: FinalityState | str | None,
    recorded_at: datetime | UTCTimestamp,
    metadata: Mapping[str, Any] | None = None,
) -> ObservationRevisionState:
    """Create the initial ``ORIGINAL`` revision state for a requirement slot."""
    entry = RevisionHistoryEntry(
        observation_id=observation_id,
        revision_number=0,
        revision_state=RevisionState.ORIGINAL,
        finality=finality,
        recorded_at=recorded_at,
        metadata=metadata or {},
    )
    return ObservationRevisionState(
        requirement_id=requirement_id,
        observable_reference=observable_reference,
        active_observation_id=entry.observation_id,
        active_revision_state=RevisionState.ORIGINAL,
        active_revision_number=0,
        history=(entry,),
        post_final_revision_occurred=False,
    )


def record_observation_revision(
    current: ObservationRevisionState,
    *,
    new_observation_id: str,
    finality: FinalityState | str | None,
    recorded_at: datetime | UTCTimestamp,
    reason: str,
    metadata: Mapping[str, Any] | None = None,
) -> ObservationRevisionState:
    """Supersede the currently active observation with a ``CORRECTED`` revision.

    Marks the previous active entry as ``SUPERSEDED`` in the immutable history
    and flags ``post_final_revision_occurred`` if any superseded entry was ``FINAL``.
    """
    if not isinstance(current, ObservationRevisionState):
        raise TypeError("current must be an ObservationRevisionState")
    ts = _req_utc(recorded_at, "recorded_at")
    new_id = _text(new_observation_id, "new_observation_id")
    why = _text(reason, "reason")

    if any(e.observation_id == new_id for e in current.history):
        raise ValueError(f"Observation id {new_id!r} already exists in revision history")
    if ts < current.history[-1].recorded_at:
        raise ValueError("recorded_at cannot precede the previous revision entry timestamp")

    prior_active = current.history[-1]
    had_final_before = current.post_final_revision_occurred or (prior_active.finality is FinalityState.FINAL)

    superseded_prior = replace(prior_active, revision_state=RevisionState.SUPERSEDED)
    next_rev_num = current.active_revision_number + 1
    new_entry = RevisionHistoryEntry(
        observation_id=new_id,
        revision_number=next_rev_num,
        revision_state=RevisionState.CORRECTED,
        finality=finality,
        recorded_at=ts,
        supersedes_observation_id=prior_active.observation_id,
        reason=why,
        metadata=metadata or {},
    )

    updated_history = current.history[:-1] + (superseded_prior, new_entry)
    return ObservationRevisionState(
        requirement_id=current.requirement_id,
        observable_reference=current.observable_reference,
        active_observation_id=new_entry.observation_id,
        active_revision_state=RevisionState.CORRECTED,
        active_revision_number=next_rev_num,
        history=updated_history,
        post_final_revision_occurred=had_final_before,
    )
