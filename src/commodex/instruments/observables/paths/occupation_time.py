"""Occupation time (range accrual / duration within bounds) along observation paths (Section 34.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ....core.calendar.durations import elapsed_hours
from .types import ObservationPath, PathCategory, _exact_decimal

__all__ = (
    "OccupationTimeResult",
    "compute_occupation_time",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class OccupationTimeResult:
    """Count and elapsed duration spent within declared ``[lower_bound, upper_bound]`` bounds."""

    path_id: str
    category: PathCategory
    lower_bound: Decimal | None
    upper_bound: Decimal | None
    occupied_point_count: int
    total_point_count: int
    point_occupation_fraction: Decimal
    occupied_hours: Decimal
    total_hours: Decimal
    duration_occupation_fraction: Decimal | None
    is_complete_path: bool
    is_realised_only: bool


def _in_bounds(
    value: Decimal,
    lower: Decimal | None,
    upper: Decimal | None,
    *,
    inclusive: bool,
) -> bool:
    if lower is not None:
        if inclusive and value < lower:
            return False
        if not inclusive and value <= lower:
            return False
    if upper is not None:
        if inclusive and value > upper:
            return False
        if not inclusive and value >= upper:
            return False
    return True


def compute_occupation_time(
    path: ObservationPath,
    *,
    lower_bound: Decimal | int | str | None = None,
    upper_bound: Decimal | int | str | None = None,
    inclusive: bool = True,
) -> OccupationTimeResult:
    """Compute point-count and elapsed-hour occupation within ``[lower_bound, upper_bound]``."""
    if not isinstance(path, ObservationPath):
        raise TypeError("path must be an ObservationPath")
    if not path.points:
        raise ValueError(f"Cannot compute occupation time on empty ObservationPath {path.path_id!r}")
    lb = _exact_decimal(lower_bound, "lower_bound") if lower_bound is not None else None
    ub = _exact_decimal(upper_bound, "upper_bound") if upper_bound is not None else None
    if lb is None and ub is None:
        raise ValueError("Provide at least one of lower_bound or upper_bound")
    if lb is not None and ub is not None and lb > ub:
        raise ValueError(f"lower_bound ({lb}) cannot exceed upper_bound ({ub})")

    occupied_pts = sum(1 for p in path.points if _in_bounds(p.value, lb, ub, inclusive=inclusive))
    total_pts = len(path.points)

    occupied_hrs = _ZERO
    total_hrs = _ZERO

    if all(p.interval is not None for p in path.points):
        for p in path.points:
            assert p.interval is not None
            h = elapsed_hours(p.interval.start, p.interval.end, as_decimal=True)
            total_hrs += h
            if _in_bounds(p.value, lb, ub, inclusive=inclusive):
                occupied_hrs += h
    else:
        # Left-step piecewise-constant duration between consecutive timestamps
        for prev, curr in zip(path.points, path.points[1:]):
            h = elapsed_hours(prev.timestamp, curr.timestamp, as_decimal=True)
            total_hrs += h
            if _in_bounds(prev.value, lb, ub, inclusive=inclusive):
                occupied_hrs += h

    dur_frac = (occupied_hrs / total_hrs) if total_hrs > _ZERO else None
    return OccupationTimeResult(
        path_id=path.path_id,
        category=path.category,
        lower_bound=lb,
        upper_bound=ub,
        occupied_point_count=occupied_pts,
        total_point_count=total_pts,
        point_occupation_fraction=Decimal(occupied_pts) / Decimal(total_pts),
        occupied_hours=occupied_hrs,
        total_hours=total_hrs,
        duration_occupation_fraction=dur_frac,
        is_complete_path=path.is_complete,
        is_realised_only=path.is_realised_only,
    )
