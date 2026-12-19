"""Path extrema statistics S_max = max(S_i) and S_min = min(S_i) (Section 34.2)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from .types import ObservationPath, PathCategory

__all__ = (
    "PathExtremaResult",
    "compute_path_extrema",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class PathExtremaResult:
    """Running/window extrema along an observation path preserving sampling and completeness caveats."""

    path_id: str
    category: PathCategory
    minimum_value: Decimal
    minimum_timestamp: datetime
    minimum_observation_id: str
    maximum_value: Decimal
    maximum_timestamp: datetime
    maximum_observation_id: str
    unit: str
    currency: str | None
    sample_count: int
    is_complete_path: bool
    is_realised_only: bool


def compute_path_extrema(path: ObservationPath) -> PathExtremaResult:
    """Compute exact ``S_min = min_i S_i`` and ``S_max = max_i S_i`` over ``path.points``."""
    if not isinstance(path, ObservationPath):
        raise TypeError("path must be an ObservationPath")
    if not path.points:
        raise ValueError(f"Cannot compute extrema on empty ObservationPath {path.path_id!r}")

    min_pt = min(path.points, key=lambda p: p.value)
    max_pt = max(path.points, key=lambda p: p.value)
    return PathExtremaResult(
        path_id=path.path_id,
        category=path.category,
        minimum_value=min_pt.value,
        minimum_timestamp=min_pt.timestamp,
        minimum_observation_id=min_pt.observation_id,
        maximum_value=max_pt.value,
        maximum_timestamp=max_pt.timestamp,
        maximum_observation_id=max_pt.observation_id,
        unit=path.unit,
        currency=path.currency,
        sample_count=len(path.points),
        is_complete_path=path.is_complete,
        is_realised_only=path.is_realised_only,
    )
