"""Lifecycle-linked mathematical payoff state record separating realised from simulated states (Section 31.3)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from ...specifications.identifiers import _text
from ..types import PayoffState
from .base import StateOrigin

__all__ = (
    "PayoffStateRecord",
    "derive_realised_state_record",
    "branch_hypothetical_state_record",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffStateRecord:
    """Immutable wrapper linking a mathematical :class:`PayoffState` to Lifecycle provenance.

    Enforces Section 31.3:
    - Realised payoff state MUST carry ``origin=StateOrigin.REALISED_LIFECYCLE`` and link back to
      its originating Lifecycle snapshot/event IDs rather than acting as an independent source of truth.
    - Hypothetical/simulated payoff states remain strictly tagged as non-realised and can never
      masquerade as realised lifecycle snapshots.
    """

    state: PayoffState
    origin: StateOrigin
    lifecycle_snapshot_id: str | None = None
    lifecycle_event_ids: tuple[str, ...] = ()
    observation_snapshot_id: str | None = None
    parent_state_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.state, PayoffState):
            raise TypeError("state must be a PayoffState")
        orig = self.origin if isinstance(self.origin, StateOrigin) else StateOrigin(str(self.origin))
        object.__setattr__(self, "origin", orig)
        if self.lifecycle_snapshot_id is not None:
            object.__setattr__(self, "lifecycle_snapshot_id", _text(self.lifecycle_snapshot_id, "lifecycle_snapshot_id"))
        object.__setattr__(self, "lifecycle_event_ids", tuple(_text(e, "lifecycle_event_id") for e in self.lifecycle_event_ids))
        if self.observation_snapshot_id is not None:
            object.__setattr__(
                self, "observation_snapshot_id", _text(self.observation_snapshot_id, "observation_snapshot_id")
            )
        if self.parent_state_id is not None:
            object.__setattr__(self, "parent_state_id", _text(self.parent_state_id, "parent_state_id"))

    @property
    def is_realised(self) -> bool:
        return self.origin.is_realised

    def with_updated_values(
        self,
        *,
        new_state_id: str,
        as_of: datetime,
        updates: Mapping[str, Any],
        step_index: int | None = None,
        origin: StateOrigin | None = None,
        lifecycle_event_id: str | None = None,
    ) -> PayoffStateRecord:
        """Pure functional state update; transitioning to hypothetical permanently clears realised status."""
        next_origin = self.origin if origin is None else origin
        if not self.is_realised and next_origin.is_realised:
            raise ValueError("Cannot promote a hypothetical payoff state back to REALISED_LIFECYCLE")

        merged = dict(self.state.values)
        merged.update(updates)
        next_state = PayoffState(
            state_id=new_state_id,
            as_of=as_of,
            step_index=self.state.step_index + 1 if step_index is None else step_index,
            cumulative_quantity=self.state.cumulative_quantity,
            inventory_level=self.state.inventory_level,
            exercise_count=self.state.exercise_count,
            barrier_triggered=self.state.barrier_triggered,
            values=merged,
            metadata=dict(self.state.metadata),
        )
        ev_ids = (
            self.lifecycle_event_ids + (lifecycle_event_id,)
            if (lifecycle_event_id is not None and next_origin.is_realised)
            else (self.lifecycle_event_ids if next_origin.is_realised else ())
        )
        return PayoffStateRecord(
            state=next_state,
            origin=next_origin,
            lifecycle_snapshot_id=self.lifecycle_snapshot_id if next_origin.is_realised else None,
            lifecycle_event_ids=ev_ids,
            observation_snapshot_id=self.observation_snapshot_id if next_origin.is_realised else None,
            parent_state_id=self.state.state_id,
        )


def derive_realised_state_record(
    *,
    state: PayoffState,
    lifecycle_snapshot_id: str,
    lifecycle_event_ids: tuple[str, ...] = (),
    observation_snapshot_id: str | None = None,
) -> PayoffStateRecord:
    """Create a realised :class:`PayoffStateRecord` explicitly linked to a Lifecycle snapshot."""
    return PayoffStateRecord(
        state=state,
        origin=StateOrigin.REALISED_LIFECYCLE,
        lifecycle_snapshot_id=lifecycle_snapshot_id,
        lifecycle_event_ids=lifecycle_event_ids,
        observation_snapshot_id=observation_snapshot_id,
    )


def branch_hypothetical_state_record(
    base_record: PayoffStateRecord,
    *,
    new_state_id: str,
    as_of: datetime,
    origin: StateOrigin = StateOrigin.HYPOTHETICAL_SIMULATED,
    value_overrides: Mapping[str, Any] | None = None,
) -> PayoffStateRecord:
    """Fork a hypothetical simulation/scenario state from a realised record without altering it."""
    if origin.is_realised:
        raise ValueError("branch_hypothetical_state_record requires a non-realised StateOrigin")
    return base_record.with_updated_values(
        new_state_id=new_state_id,
        as_of=as_of,
        updates=value_overrides or {},
        step_index=base_record.state.step_index,
        origin=origin,
    )
