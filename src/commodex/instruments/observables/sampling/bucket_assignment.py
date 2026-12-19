"""Bucket assignment for regular and irregular observations across explicit time buckets (Section 29.2)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from ..types import ObservationWindow
from .sampling_windows import contains_timestamp
from .types import BucketLabelSide, IntervalBoundaryMode, SampleInput

__all__ = (
    "AssignedBucket",
    "BucketAssignmentResult",
    "assign_samples_to_buckets",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class AssignedBucket:
    """Single time bucket with its label timestamp and chronologically ordered assigned samples."""

    bucket_index: int
    window: ObservationWindow
    label_timestamp: datetime
    samples: tuple[SampleInput, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class BucketAssignmentResult:
    """Complete bucket assignment reporting both bucketed samples and any out-of-range unassigned samples."""

    buckets: tuple[AssignedBucket, ...]
    unassigned_samples: tuple[SampleInput, ...]
    boundary_mode: IntervalBoundaryMode
    label_side: BucketLabelSide


def assign_samples_to_buckets(
    samples: Sequence[SampleInput],
    buckets: Sequence[ObservationWindow],
    *,
    boundary_mode: IntervalBoundaryMode = IntervalBoundaryMode.LEFT_CLOSED_RIGHT_OPEN,
    label_side: BucketLabelSide = BucketLabelSide.LEFT,
) -> BucketAssignmentResult:
    """Assign each sample into matching time bucket(s) and report any unassigned observations explicitly."""
    if not buckets:
        raise ValueError("buckets cannot be empty")
    for b in buckets:
        if not isinstance(b, ObservationWindow):
            raise TypeError("All buckets must be ObservationWindow instances")
    for s in samples:
        if not isinstance(s, SampleInput):
            raise TypeError("All samples must be SampleInput instances")

    per_bucket: list[list[SampleInput]] = [[] for _ in buckets]
    unassigned: list[SampleInput] = []

    for s in sorted(samples, key=lambda x: x.timestamp):
        matched = False
        for idx, win in enumerate(buckets):
            if contains_timestamp(win, s.timestamp, boundary_mode=boundary_mode):
                per_bucket[idx].append(s)
                matched = True
        if not matched:
            unassigned.append(s)

    assigned = tuple(
        AssignedBucket(
            bucket_index=idx,
            window=win,
            label_timestamp=win.start if label_side is BucketLabelSide.LEFT else win.end,
            samples=tuple(per_bucket[idx]),
        )
        for idx, win in enumerate(buckets)
    )
    return BucketAssignmentResult(
        buckets=assigned,
        unassigned_samples=tuple(unassigned),
        boundary_mode=boundary_mode,
        label_side=label_side,
    )
