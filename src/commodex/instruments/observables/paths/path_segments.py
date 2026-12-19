"""Segmented observation paths with distinct rules or densities across subperiods (Section 34.1)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ...specifications.identifiers import _text
from ..types import ObservationWindow
from .types import ObservationPath, PathCategory, PathSamplingDensity

__all__ = (
    "PathSegment",
    "SegmentedObservationPath",
    "build_segmented_path",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class PathSegment:
    """Single subperiod segment carrying its own window, path, and monitoring/density rule."""

    segment_id: str
    window: ObservationWindow
    path: ObservationPath
    required_density: PathSamplingDensity = PathSamplingDensity.SPARSE_OR_DISCRETE
    label: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "segment_id", _text(self.segment_id, "segment_id"))
        if not isinstance(self.window, ObservationWindow):
            raise TypeError("window must be an ObservationWindow")
        if not isinstance(self.path, ObservationPath):
            raise TypeError("path must be an ObservationPath")


@dataclass(frozen=True, slots=True, kw_only=True)
class SegmentedObservationPath:
    """Immutable sequence of ordered :class:`PathSegment` subperiods (e.g. window barriers, step-up schedules)."""

    path_id: str
    observable_reference: str
    segments: tuple[PathSegment, ...]
    category: PathCategory = PathCategory.SEGMENTED

    def __post_init__(self) -> None:
        object.__setattr__(self, "path_id", _text(self.path_id, "path_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        segs = tuple(self.segments)
        if not segs:
            raise ValueError("SegmentedObservationPath requires at least one segment")
        for prev, curr in zip(segs, segs[1:]):
            if curr.window.start < prev.window.end:
                raise ValueError("Path segments must be non-overlapping and chronological")
        object.__setattr__(self, "segments", segs)


def build_segmented_path(
    path_id: str,
    *,
    observable_reference: str,
    segments: Sequence[PathSegment],
) -> SegmentedObservationPath:
    """Create a :class:`SegmentedObservationPath` from ordered non-overlapping segments."""
    return SegmentedObservationPath(
        path_id=path_id,
        observable_reference=observable_reference,
        segments=tuple(segments),
    )
