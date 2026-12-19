"""Append-only revision ingestion with idempotency, conflict, and cycle detection (Section 37.2 & 37.3)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from .types import (
    RevisionConflictError,
    RevisionConflictKind,
    RevisionCycleError,
    RevisionRecord,
    _req_utc,
)

__all__ = (
    "RevisionIngestionResult",
    "detect_revision_cycles",
    "record_revision",
    "get_original_observation",
    "get_latest_observation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class RevisionIngestionResult:
    """Result of append-only, idempotent ingestion of a :class:`RevisionRecord`."""

    records: tuple[RevisionRecord, ...]
    ingested_record: RevisionRecord
    was_idempotent_duplicate: bool
    chain_length: int


def detect_revision_cycles(records: Sequence[RevisionRecord]) -> tuple[str, ...]:
    """Return the first detected supersession cycle of observation IDs, or ``()`` if acyclic."""
    by_id = {r.observation_id: r for r in records}
    state: dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=done

    for start_id in by_id:
        if state.get(start_id, 0) != 0:
            continue
        path: list[str] = []
        curr: str | None = start_id
        while curr is not None and curr in by_id:
            st = state.get(curr, 0)
            if st == 1:
                idx = path.index(curr)
                return tuple(path[idx:] + [curr])
            if st == 2:
                break
            state[curr] = 1
            path.append(curr)
            curr = by_id[curr].supersedes_observation_id
        for node in path:
            state[node] = 2
    return ()


def record_revision(
    existing: Sequence[RevisionRecord],
    new_record: RevisionRecord,
    *,
    allow_idempotent_duplicate: bool = True,
    require_known_predecessor: bool = True,
) -> RevisionIngestionResult:
    """Append ``new_record`` to an append-only sequence of revisions (Section 37.2).

    Enforces Section 37.3 invariants:
    - Append-only (original records are never mutated or dropped).
    - Idempotent ingestion (identical ``content_fingerprint`` or matching ``idempotency_key`` + fingerprint).
    - Conflict detection (duplicate ID with different payload, forked supersession, duplicate revision number).
    - Cycle detection (raises :class:`RevisionCycleError`).
    """
    if not isinstance(new_record, RevisionRecord):
        raise TypeError("new_record must be a RevisionRecord")
    current = tuple(existing)
    for r in current:
        if not isinstance(r, RevisionRecord):
            raise TypeError("All existing elements must be RevisionRecord instances")

    if current:
        ref = current[0].observable_reference
        s_key = current[0].series_key
        if new_record.observable_reference != ref or new_record.series_key != s_key:
            raise RevisionConflictError(
                f"Series mismatch: expected ({ref!r}, {s_key!r}), "
                f"got ({new_record.observable_reference!r}, {new_record.series_key!r})",
                conflict_kind=RevisionConflictKind.SERIES_MISMATCH,
            )

    # Idempotency & duplicate ID conflict checks
    for rec in current:
        if rec.observation_id == new_record.observation_id:
            if rec.content_fingerprint == new_record.content_fingerprint and allow_idempotent_duplicate:
                return RevisionIngestionResult(
                    records=current,
                    ingested_record=rec,
                    was_idempotent_duplicate=True,
                    chain_length=len(current),
                )
            raise RevisionConflictError(
                f"Conflicting duplicate observation_id {new_record.observation_id!r}",
                conflict_kind=RevisionConflictKind.DUPLICATE_ID_MISMATCH,
            )
        if (
            new_record.idempotency_key is not None
            and rec.idempotency_key == new_record.idempotency_key
        ):
            if rec.content_fingerprint == new_record.content_fingerprint and allow_idempotent_duplicate:
                return RevisionIngestionResult(
                    records=current,
                    ingested_record=rec,
                    was_idempotent_duplicate=True,
                    chain_length=len(current),
                )
            raise RevisionConflictError(
                f"Conflicting payload for idempotency_key {new_record.idempotency_key!r}",
                conflict_kind=RevisionConflictKind.DUPLICATE_ID_MISMATCH,
            )

    # Duplicate revision number check
    if any(r.revision_number == new_record.revision_number for r in current):
        raise RevisionConflictError(
            f"Duplicate revision_number {new_record.revision_number} in chain",
            conflict_kind=RevisionConflictKind.DUPLICATE_REVISION_NUMBER,
        )

    # Predecessor existence & fork detection
    existing_ids = {r.observation_id for r in current}
    if new_record.supersedes_observation_id is not None:
        if require_known_predecessor and new_record.supersedes_observation_id not in existing_ids:
            raise RevisionConflictError(
                f"Unknown predecessor observation_id {new_record.supersedes_observation_id!r}",
                conflict_kind=RevisionConflictKind.UNKNOWN_PREDECESSOR,
            )
        if any(r.supersedes_observation_id == new_record.supersedes_observation_id for r in current):
            raise RevisionConflictError(
                f"Forked supersession: predecessor {new_record.supersedes_observation_id!r} "
                "is already superseded by another revision",
                conflict_kind=RevisionConflictKind.FORKED_SUPERSESSION,
            )

    updated = current + (new_record,)

    # Cycle detection
    cycle = detect_revision_cycles(updated)
    if cycle:
        raise RevisionCycleError(f"Supersession cycle detected: {' -> '.join(cycle)}")

    return RevisionIngestionResult(
        records=updated,
        ingested_record=new_record,
        was_idempotent_duplicate=False,
        chain_length=len(updated),
    )


def get_original_observation(
    records: Sequence[RevisionRecord],
    *,
    as_of: datetime | UTCTimestamp | None = None,
) -> RevisionRecord | None:
    """Return the original (earliest revision / root) observation, optionally filtered by ``as_of`` (Section 37.2)."""
    seq = tuple(records)
    if as_of is not None:
        cutoff = _req_utc(as_of, "as_of")
        seq = tuple(r for r in seq if r.knowledge_time <= cutoff)
    if not seq:
        return None
    roots = [r for r in seq if r.supersedes_observation_id is None]
    candidates = roots if roots else list(seq)
    return min(candidates, key=lambda r: (r.revision_number, r.published_at))


def get_latest_observation(
    records: Sequence[RevisionRecord],
    *,
    as_of: datetime | UTCTimestamp | None = None,
    include_withdrawn: bool = False,
) -> RevisionRecord | None:
    """Return the latest revision (by revision_number & knowledge_time) as of ``as_of`` (Section 37.2)."""
    seq = tuple(records)
    if as_of is not None:
        cutoff = _req_utc(as_of, "as_of")
        seq = tuple(r for r in seq if r.knowledge_time <= cutoff)
    if not seq:
        return None
    latest = max(seq, key=lambda r: (r.revision_number, r.knowledge_time, r.published_at))
    if latest.is_withdrawal and not include_withdrawn:
        return None
    return latest
