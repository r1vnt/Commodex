"""Path continuity, gap detection, and continuous-monitoring verification (Section 34.2)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .types import ObservationPath, PathSamplingDensity

__all__ = (
    "PathGap",
    "PathContinuityReport",
    "assess_path_continuity",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class PathGap:
    """Detected gap exceeding ``max_allowed_gap`` between consecutive path points."""

    start: datetime
    end: datetime
    duration: timedelta


@dataclass(frozen=True, slots=True, kw_only=True)
class PathContinuityReport:
    """Continuity assessment of an :class:`ObservationPath`."""

    path_id: str
    point_count: int
    duplicate_timestamp_count: int
    gaps: tuple[PathGap, ...]
    is_continuous_verified: bool
    has_gaps: bool


def assess_path_continuity(
    path: ObservationPath,
    *,
    max_allowed_gap: timedelta | None = None,
) -> PathContinuityReport:
    """Inspect ``path`` for duplicate timestamps, excessive inter-point gaps, and continuous verification."""
    if not isinstance(path, ObservationPath):
        raise TypeError("path must be an ObservationPath")
    if max_allowed_gap is not None and max_allowed_gap <= timedelta(0):
        raise ValueError("max_allowed_gap must be positive")

    dups = 0
    gaps: list[PathGap] = []
    for prev, curr in zip(path.points, path.points[1:]):
        delta = curr.timestamp - prev.timestamp
        if delta == timedelta(0):
            dups += 1
        elif max_allowed_gap is not None and delta > max_allowed_gap:
            gaps.append(PathGap(start=prev.timestamp, end=curr.timestamp, duration=delta))

    is_cont = (
        path.sampling_density is PathSamplingDensity.CONTINUOUS_VERIFIED
        and path.is_complete
        and len(gaps) == 0
    )
    return PathContinuityReport(
        path_id=path.path_id,
        point_count=len(path.points),
        duplicate_timestamp_count=dups,
        gaps=tuple(gaps),
        is_continuous_verified=is_cont,
        has_gaps=len(gaps) > 0,
    )
