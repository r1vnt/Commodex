"""Partial realised observation paths covering only part of a required window (Section 34.1)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from ..enums import ObservationOrigin
from ..types import ObservationWindow
from .types import ObservationPath, PathCategory, PathPoint, PathSamplingDensity, _req_utc

__all__ = (
    "create_partial_realised_path",
    "combine_partial_with_projection",
)


def create_partial_realised_path(
    path_id: str,
    *,
    observable_reference: str,
    points: Sequence[PathPoint],
    unit: str,
    required_window: ObservationWindow,
    as_of: datetime,
    currency: str | None = None,
    sampling_density: PathSamplingDensity | str = PathSamplingDensity.SPARSE_OR_DISCRETE,
    **kwargs: Any,
) -> ObservationPath:
    """Create a partial realised path covering observed history up to ``as_of`` within ``required_window``."""
    pts = tuple(points)
    cutoff = _req_utc(as_of, "as_of")
    for p in pts:
        if not p.is_realised:
            raise ValueError("Partial realised path cannot contain non-realised points")
        if p.timestamp > cutoff:
            raise ValueError(f"Point {p.observation_id!r} timestamp exceeds as_of cutoff")
    kwargs.pop("category", None)
    kwargs.pop("is_complete", None)
    kwargs.pop("origin", None)
    return ObservationPath(
        path_id=path_id,
        observable_reference=observable_reference,
        category=PathCategory.PARTIAL_REALISED,
        points=pts,
        unit=unit,
        currency=currency,
        required_window=required_window,
        sampling_density=sampling_density,
        is_complete=False,
        as_of=cutoff,
        origin=ObservationOrigin.OBSERVED,
        **kwargs,
    )


def combine_partial_with_projection(
    partial_realised: ObservationPath,
    projected: ObservationPath,
    *,
    path_id: str,
) -> ObservationPath:
    """Combine a partial realised history with future projected/scenario points into a SCENARIO/FORECAST path.

    Preserves ``is_realised=True`` on historical points and ``is_realised=False`` on future points,
    marking the combined path non-realised so it is never confused with confirmed settlement history.
    """
    if partial_realised.observable_reference != projected.observable_reference:
        raise ValueError("Cannot combine paths with different observable_reference")
    if partial_realised.unit != projected.unit or partial_realised.currency != projected.currency:
        raise ValueError("Cannot combine paths with mismatched unit or currency")

    last_real = partial_realised.points[-1].timestamp if partial_realised.points else None
    future_pts = tuple(
        p for p in projected.points if last_real is None or p.timestamp > last_real
    )
    combined_pts = partial_realised.points + future_pts
    return ObservationPath(
        path_id=path_id,
        observable_reference=partial_realised.observable_reference,
        category=PathCategory.SCENARIO if projected.category is PathCategory.SCENARIO else PathCategory.FORECAST,
        points=combined_pts,
        unit=partial_realised.unit,
        currency=partial_realised.currency,
        required_window=partial_realised.required_window or projected.required_window,
        sampling_density=partial_realised.sampling_density,
        is_complete=False,
        as_of=partial_realised.as_of,
        origin=ObservationOrigin.CALCULATED,
        metadata={
            "realised_point_count": len(partial_realised.points),
            "projected_point_count": len(future_pts),
            "source_realised_path_id": partial_realised.path_id,
            "source_projected_path_id": projected.path_id,
        },
    )
