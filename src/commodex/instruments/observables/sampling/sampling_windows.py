"""Sampling window boundary evaluation, filtering, and duplicate-timestamp policies (Section 29.2)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from ..types import ObservationWindow
from .types import (
    DuplicateTimestampPolicy,
    IntervalBoundaryMode,
    SampleInput,
    _req_utc,
)

__all__ = (
    "SamplingWindowSpec",
    "contains_timestamp",
    "apply_duplicate_policy",
    "select_window_samples",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SamplingWindowSpec:
    """Explicit sampling window with boundary semantics, duplicate policy, and minimum sample count."""

    window: ObservationWindow
    boundary_mode: IntervalBoundaryMode = IntervalBoundaryMode.LEFT_CLOSED_RIGHT_OPEN
    duplicate_policy: DuplicateTimestampPolicy = DuplicateTimestampPolicy.KEEP_ALL
    min_sample_count: int = 1
    is_partial_window: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.window, ObservationWindow):
            raise TypeError("window must be an ObservationWindow")
        object.__setattr__(
            self,
            "boundary_mode",
            self.boundary_mode
            if isinstance(self.boundary_mode, IntervalBoundaryMode)
            else IntervalBoundaryMode(str(self.boundary_mode)),
        )
        object.__setattr__(
            self,
            "duplicate_policy",
            self.duplicate_policy
            if isinstance(self.duplicate_policy, DuplicateTimestampPolicy)
            else DuplicateTimestampPolicy(str(self.duplicate_policy)),
        )
        if isinstance(self.min_sample_count, bool) or not isinstance(self.min_sample_count, int) or self.min_sample_count < 0:
            raise ValueError("min_sample_count must be a non-negative integer")
        if not isinstance(self.is_partial_window, bool):
            raise TypeError("is_partial_window must be a bool")


def contains_timestamp(
    window: ObservationWindow,
    timestamp: datetime,
    *,
    boundary_mode: IntervalBoundaryMode = IntervalBoundaryMode.LEFT_CLOSED_RIGHT_OPEN,
) -> bool:
    """Return True if aware UTC ``timestamp`` falls inside ``window`` under ``boundary_mode``."""
    ts = _req_utc(timestamp, "timestamp")
    if boundary_mode is IntervalBoundaryMode.LEFT_CLOSED_RIGHT_OPEN:
        return window.start <= ts < window.end
    if boundary_mode is IntervalBoundaryMode.LEFT_OPEN_RIGHT_CLOSED:
        return window.start < ts <= window.end
    if boundary_mode is IntervalBoundaryMode.CLOSED:
        return window.start <= ts <= window.end
    return window.start < ts < window.end


def apply_duplicate_policy(
    samples: Sequence[SampleInput],
    *,
    duplicate_policy: DuplicateTimestampPolicy = DuplicateTimestampPolicy.KEEP_ALL,
) -> tuple[SampleInput, ...]:
    """Sort chronologically (preserving input order for ties) and resolve duplicate timestamps per policy."""
    ordered = sorted(samples, key=lambda s: s.timestamp)
    if duplicate_policy is DuplicateTimestampPolicy.KEEP_ALL:
        return tuple(ordered)

    seen: dict[datetime, int] = {}
    result: list[SampleInput] = []
    for s in ordered:
        if s.timestamp in seen:
            if duplicate_policy is DuplicateTimestampPolicy.RAISE:
                raise ValueError(f"Duplicate timestamp {s.timestamp.isoformat()} encountered under policy=RAISE")
            if duplicate_policy is DuplicateTimestampPolicy.KEEP_FIRST:
                continue
            # KEEP_LAST
            result[seen[s.timestamp]] = s
        else:
            seen[s.timestamp] = len(result)
            result.append(s)
    return tuple(result)


def _check_uniform_unit(samples: Sequence[SampleInput]) -> str | None:
    if not samples:
        return None
    u0 = samples[0].unit
    for s in samples[1:]:
        if s.unit != u0:
            raise ValueError(f"Unit mismatch in sampling window: {u0!r} vs {s.unit!r} on {s.observation_id!r}")
    return u0


def select_window_samples(
    samples: Sequence[SampleInput],
    *,
    window: ObservationWindow,
    boundary_mode: IntervalBoundaryMode = IntervalBoundaryMode.LEFT_CLOSED_RIGHT_OPEN,
    duplicate_policy: DuplicateTimestampPolicy = DuplicateTimestampPolicy.KEEP_ALL,
) -> tuple[SampleInput, ...]:
    """Filter ``samples`` to ``window`` under explicit boundaries, verify unit uniformity, and apply duplicate policy."""
    for s in samples:
        if not isinstance(s, SampleInput):
            raise TypeError("All inputs must be SampleInput instances")
    inside = [s for s in samples if contains_timestamp(window, s.timestamp, boundary_mode=boundary_mode)]
    resolved = apply_duplicate_policy(inside, duplicate_policy=duplicate_policy)
    _check_uniform_unit(resolved)
    return resolved
