"""Persistent in-memory history. Every append returns a new immutable log."""

from dataclasses import dataclass, replace

from ..amendments.types import AmendmentResult, LifecycleVersion, as_version
from ..events.base import to_canonical_event
from ..obligations.types import ObligationState
from ..state import InstrumentState
from ..types import LifecycleEvent, LifecycleId, TemporalPoint, _temporal_point


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    known_at: TemporalPoint
    value: LifecycleEvent | LifecycleVersion | ObligationState

    def __post_init__(self):
        at = _temporal_point(self.known_at, "known_at")
        if at is None:
            raise ValueError("Supply known_at when recording time is unavailable")
        object.__setattr__(self, "known_at", at)


@dataclass(frozen=True, slots=True)
class LifecycleHistory:
    """Initial state must predate all queries. State changes belong in the log."""

    lifecycle_id: LifecycleId
    initial: InstrumentState
    entries: tuple[HistoryEntry, ...] = ()

    def __post_init__(self):
        from .validation import validate_history

        object.__setattr__(self, "lifecycle_id", LifecycleId(self.lifecycle_id))
        object.__setattr__(self, "entries", tuple(self.entries))
        validate_history(self)

    def _append(self, value, known_at):
        return replace(self, entries=(*self.entries, HistoryEntry(known_at, value)))

    def append_event(self, event, *, known_at=None):
        event = to_canonical_event(event)
        return self._append(event, known_at or event.recorded_at or event.published_at)

    def append_result(self, result):
        from ..processing import ProcessingStatus

        if result.simulated or result.status != ProcessingStatus.PROCESSED:
            raise ValueError("Only committed processing results can enter history")
        return self.append_event(result.applied_event, known_at=result.as_of)

    def append_schedule(self, schedule, *, known_at=None):
        version = schedule.amended_version if isinstance(schedule, AmendmentResult) else as_version(schedule)
        revision = version.revision
        if known_at is None:
            # An inherited baseline as_of cannot date an undated amendment.
            known_at = (revision.recorded_at or revision.published_at) if revision else version.schedule.as_of
        return self._append(version, known_at)

    def append_obligations(self, obligations: ObligationState, *, known_at):
        return self._append(obligations, known_at)

    def snapshot(self, effective_at, *, known_at=None, **references):
        from .snapshots import create_snapshot

        return create_snapshot(self, effective_at, known_at=known_at, **references)

    def fingerprint(self):
        from .audit_trail import lifecycle_fingerprint

        return lifecycle_fingerprint(self)
