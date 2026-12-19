"""Threshold breach counts and directional crossing detection along observation paths (Section 34.2)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from .types import ObservationPath, PathCategory, PathPoint, _exact_decimal

__all__ = (
    "ThresholdCrossingEvent",
    "ThresholdCrossingSummary",
    "detect_threshold_crossings",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ThresholdCrossingEvent:
    """Single directional transition across a threshold level between consecutive observed points."""

    direction: str  # "upward" or "downward"
    prior_point: PathPoint
    crossing_point: PathPoint
    threshold: Decimal


@dataclass(frozen=True, slots=True, kw_only=True)
class ThresholdCrossingSummary:
    """Counts and crossing events relative to a contractual threshold along an observation path."""

    path_id: str
    category: PathCategory
    threshold: Decimal
    unit: str
    above_count: int
    below_count: int
    at_threshold_count: int
    upward_crossings: tuple[ThresholdCrossingEvent, ...]
    downward_crossings: tuple[ThresholdCrossingEvent, ...]
    first_breach_timestamp: datetime | None
    is_realised_only: bool


def detect_threshold_crossings(
    path: ObservationPath,
    *,
    threshold: Decimal | int | str,
    breach_side: str = "above",
    inclusive_breach: bool = True,
) -> ThresholdCrossingSummary:
    """Count points above/below ``threshold`` and detect upward/downward crossings along ``path``."""
    if not isinstance(path, ObservationPath):
        raise TypeError("path must be an ObservationPath")
    lvl = _exact_decimal(threshold, "threshold")
    if breach_side not in ("above", "below"):
        raise ValueError("breach_side must be 'above' or 'below'")

    above = 0
    below = 0
    equal = 0
    first_breach: datetime | None = None

    for p in path.points:
        if p.value > lvl:
            above += 1
        elif p.value < lvl:
            below += 1
        else:
            equal += 1

        is_breach = (
            (p.value >= lvl if inclusive_breach else p.value > lvl)
            if breach_side == "above"
            else (p.value <= lvl if inclusive_breach else p.value < lvl)
        )
        if is_breach and first_breach is None:
            first_breach = p.timestamp

    up_cross: list[ThresholdCrossingEvent] = []
    down_cross: list[ThresholdCrossingEvent] = []
    for prev, curr in zip(path.points, path.points[1:]):
        if prev.value < lvl <= curr.value:
            up_cross.append(ThresholdCrossingEvent(direction="upward", prior_point=prev, crossing_point=curr, threshold=lvl))
        elif prev.value > lvl >= curr.value:
            down_cross.append(ThresholdCrossingEvent(direction="downward", prior_point=prev, crossing_point=curr, threshold=lvl))

    return ThresholdCrossingSummary(
        path_id=path.path_id,
        category=path.category,
        threshold=lvl,
        unit=path.unit,
        above_count=above,
        below_count=below,
        at_threshold_count=equal,
        upward_crossings=tuple(up_cross),
        downward_crossings=tuple(down_cross),
        first_breach_timestamp=first_breach,
        is_realised_only=path.is_realised_only,
    )
