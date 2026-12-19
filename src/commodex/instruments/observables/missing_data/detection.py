"""Missing-data gap detection and summary metrics (Section 39)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from .types import DataSlot, _req_utc

__all__ = (
    "MissingGap",
    "MissingDataDetectionReport",
    "detect_missing_data",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class MissingGap:
    """Contiguous run of missing observation slots."""

    start_index: int
    end_index: int
    slot_ids: tuple[str, ...]
    start_timestamp: datetime
    end_timestamp: datetime
    length: int


@dataclass(frozen=True, slots=True, kw_only=True)
class MissingDataDetectionReport:
    """Structured report of all missing and pending slots in a series."""

    total_slots: int
    observed_count: int
    missing_count: int
    not_yet_due_count: int
    stale_count: int
    missing_slot_ids: tuple[str, ...]
    gaps: tuple[MissingGap, ...]
    max_consecutive_missing: int
    missing_ratio: Decimal


def detect_missing_data(
    slots: Sequence[DataSlot],
    *,
    as_of: datetime | UTCTimestamp | None = None,
) -> MissingDataDetectionReport:
    """Detect missing observation slots and contiguous gaps across ``slots``."""
    eval_ts = _req_utc(as_of, "as_of") if as_of is not None else None
    seq = tuple(slots)
    for s in seq:
        if not isinstance(s, DataSlot):
            raise TypeError("All slots must be DataSlot instances")

    missing_ids: list[str] = []
    not_yet_due = 0
    stale = 0
    gaps: list[MissingGap] = []

    run_start: int | None = None
    for idx, slot in enumerate(seq):
        if slot.is_stale:
            stale += 1
        if slot.is_missing:
            missing_ids.append(slot.slot_id)
            if eval_ts is not None and slot.due_at is not None and eval_ts < slot.due_at:
                not_yet_due += 1
            if run_start is None:
                run_start = idx
        elif run_start is not None:
            seg = seq[run_start:idx]
            gaps.append(
                MissingGap(
                    start_index=run_start,
                    end_index=idx - 1,
                    slot_ids=tuple(x.slot_id for x in seg),
                    start_timestamp=seg[0].timestamp,
                    end_timestamp=seg[-1].timestamp,
                    length=len(seg),
                )
            )
            run_start = None

    if run_start is not None:
        seg = seq[run_start:]
        gaps.append(
            MissingGap(
                start_index=run_start,
                end_index=len(seq) - 1,
                slot_ids=tuple(x.slot_id for x in seg),
                start_timestamp=seg[0].timestamp,
                end_timestamp=seg[-1].timestamp,
                length=len(seg),
            )
        )

    total = len(seq)
    miss_cnt = len(missing_ids)
    max_consec = max((g.length for g in gaps), default=0)
    ratio = (Decimal(miss_cnt) / Decimal(total)) if total > 0 else _ZERO

    return MissingDataDetectionReport(
        total_slots=total,
        observed_count=total - miss_cnt,
        missing_count=miss_cnt,
        not_yet_due_count=not_yet_due,
        stale_count=stale,
        missing_slot_ids=tuple(missing_ids),
        gaps=tuple(gaps),
        max_consecutive_missing=max_consec,
        missing_ratio=ratio,
    )
