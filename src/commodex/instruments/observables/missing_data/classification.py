"""Root-cause classification of missing, pending, withheld, and stale observation slots (Section 39)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from .types import DataSlot, MissingDataCause, _req_utc

__all__ = (
    "ClassifiedMissingSlot",
    "classify_missing_slot",
    "classify_missing_slots",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ClassifiedMissingSlot:
    """Missingness classification for one :class:`DataSlot`."""

    slot_id: str
    cause: MissingDataCause
    is_pending_not_yet_due: bool
    is_withheld: bool
    is_stale: bool
    reason: str


def classify_missing_slot(
    slot: DataSlot,
    *,
    as_of: datetime | UTCTimestamp | None = None,
) -> ClassifiedMissingSlot:
    """Classify the root cause of a missing or stale :class:`DataSlot`."""
    if not isinstance(slot, DataSlot):
        raise TypeError("slot must be a DataSlot")
    eval_ts = _req_utc(as_of, "as_of") if as_of is not None else None

    if slot.is_withheld:
        return ClassifiedMissingSlot(
            slot_id=slot.slot_id,
            cause=MissingDataCause.WITHHELD,
            is_pending_not_yet_due=False,
            is_withheld=True,
            is_stale=slot.is_stale,
            reason="Observation exists but is withheld/restricted",
        )
    if slot.cause is not None:
        return ClassifiedMissingSlot(
            slot_id=slot.slot_id,
            cause=slot.cause,
            is_pending_not_yet_due=slot.cause is MissingDataCause.NOT_YET_DUE,
            is_withheld=slot.cause is MissingDataCause.WITHHELD,
            is_stale=slot.is_stale or slot.cause is MissingDataCause.STALE,
            reason=f"Explicitly classified as {slot.cause.value}",
        )
    if eval_ts is not None and slot.due_at is not None and eval_ts < slot.due_at:
        return ClassifiedMissingSlot(
            slot_id=slot.slot_id,
            cause=MissingDataCause.NOT_YET_DUE,
            is_pending_not_yet_due=True,
            is_withheld=False,
            is_stale=False,
            reason="Expected publication time has not yet elapsed at as_of",
        )
    if slot.is_stale:
        return ClassifiedMissingSlot(
            slot_id=slot.slot_id,
            cause=MissingDataCause.STALE,
            is_pending_not_yet_due=False,
            is_withheld=False,
            is_stale=True,
            reason="Observation exceeded freshness tolerance",
        )
    if eval_ts is not None and slot.due_at is not None and eval_ts >= slot.due_at:
        return ClassifiedMissingSlot(
            slot_id=slot.slot_id,
            cause=MissingDataCause.NOT_PUBLISHED,
            is_pending_not_yet_due=False,
            is_withheld=False,
            is_stale=False,
            reason="Due time passed without publication",
        )
    return ClassifiedMissingSlot(
        slot_id=slot.slot_id,
        cause=MissingDataCause.UNKNOWN,
        is_pending_not_yet_due=False,
        is_withheld=False,
        is_stale=False,
        reason="Missing observation with unspecified cause",
    )


def classify_missing_slots(
    slots: Sequence[DataSlot],
    *,
    as_of: datetime | UTCTimestamp | None = None,
) -> tuple[ClassifiedMissingSlot, ...]:
    """Classify all missing or stale slots in ``slots``."""
    return tuple(
        classify_missing_slot(s, as_of=as_of)
        for s in slots
        if s.is_missing or s.is_stale
    )
