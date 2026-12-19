"""Cumulative observation statistics over additive observation paths (Section 34.2)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from .types import ObservationPath, PathCategory

__all__ = (
    "PathCumulativePoint",
    "PathCumulativeResult",
    "compute_path_cumulative",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class PathCumulativePoint:
    """Running cumulative total at one step along an additive path."""

    timestamp: datetime
    observation_id: str
    incremental_value: Decimal
    cumulative_value: Decimal


@dataclass(frozen=True, slots=True, kw_only=True)
class PathCumulativeResult:
    """Cumulative trajectory and total across an additive :class:`ObservationPath`."""

    path_id: str
    category: PathCategory
    total: Decimal
    unit: str
    currency: str | None
    trajectory: tuple[PathCumulativePoint, ...]
    is_complete_path: bool
    is_realised_only: bool


def compute_path_cumulative(
    path: ObservationPath,
    *,
    require_additive_flag: bool = True,
) -> PathCumulativeResult:
    """Compute exact cumulative sum along ``path`` (rejecting non-additive points by default)."""
    if not isinstance(path, ObservationPath):
        raise TypeError("path must be an ObservationPath")
    if not path.points:
        raise ValueError(f"Cannot compute cumulative sum on empty ObservationPath {path.path_id!r}")

    running = _ZERO
    traj: list[PathCumulativePoint] = []
    for p in path.points:
        if require_additive_flag and not p.is_additive:
            raise ValueError(
                f"Point {p.observation_id!r} in path {path.path_id!r} has is_additive=False; "
                "cumulative sum requires additive observations"
            )
        running += p.value
        traj.append(
            PathCumulativePoint(
                timestamp=p.timestamp,
                observation_id=p.observation_id,
                incremental_value=p.value,
                cumulative_value=running,
            )
        )

    return PathCumulativeResult(
        path_id=path.path_id,
        category=path.category,
        total=running,
        unit=path.unit,
        currency=path.currency,
        trajectory=tuple(traj),
        is_complete_path=path.is_complete,
        is_realised_only=path.is_realised_only,
    )
