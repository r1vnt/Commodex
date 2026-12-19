"""Realised externally observed history paths (Section 34.1)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from ..enums import ObservationOrigin
from .types import ObservationPath, PathCategory, PathPoint, PathSamplingDensity

__all__ = (
    "create_realised_path",
)


def create_realised_path(
    path_id: str,
    *,
    observable_reference: str,
    points: Sequence[PathPoint],
    unit: str,
    currency: str | None = None,
    sampling_density: PathSamplingDensity | str = PathSamplingDensity.SPARSE_OR_DISCRETE,
    is_complete: bool = True,
    **kwargs: Any,
) -> ObservationPath:
    """Create an externally observed realised :class:`ObservationPath` (rejects non-realised points)."""
    pts = tuple(points)
    if any(not p.is_realised for p in pts):
        raise ValueError("Realised path cannot contain non-realised (forecast/scenario/simulated) points")
    kwargs.pop("category", None)
    kwargs.pop("origin", None)
    return ObservationPath(
        path_id=path_id,
        observable_reference=observable_reference,
        category=PathCategory.REALISED,
        points=pts,
        unit=unit,
        currency=currency,
        sampling_density=sampling_density,
        is_complete=is_complete,
        origin=ObservationOrigin.OBSERVED,
        **kwargs,
    )
