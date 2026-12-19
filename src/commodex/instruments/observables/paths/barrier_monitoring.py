"""Epistemologically strict continuous & discrete barrier monitoring (Section 34.2).

A sparsely observed price path does NOT establish that a continuous barrier was never
crossed. Returns one of:
- ``CONFIRMED_TRIGGERED``
- ``CONFIRMED_NOT_TRIGGERED`` (ONLY when monitoring is complete and matches continuous/discrete requirement)
- ``NOT_TRIGGERED_AT_OBSERVED_POINTS`` (when observed points did not breach, but continuous/complete coverage is unproven)
- ``INDETERMINATE`` (empty path or non-realised forecast/scenario/simulated path)
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from ..schedules.types import MonitoringMode
from .types import (
    BarrierMonitoringOutcome,
    ObservationPath,
    PathCategory,
    PathPoint,
    PathSamplingDensity,
    _exact_decimal,
)

__all__ = (
    "BarrierDirection",
    "BarrierMonitoringResult",
    "evaluate_barrier_monitoring",
)


class BarrierDirection(StrEnum):
    """Direction of barrier activation."""

    UP = "up"
    DOWN = "down"


@dataclass(frozen=True, slots=True, kw_only=True)
class BarrierMonitoringResult:
    """Immutable barrier evaluation result separating confirmed realised facts from sparse/hypothetical checks."""

    path_id: str
    path_category: PathCategory
    barrier_level: Decimal
    direction: BarrierDirection
    required_monitoring_mode: MonitoringMode
    path_sampling_density: PathSamplingDensity
    outcome: BarrierMonitoringOutcome
    is_confirmed_realised: bool
    hypothetical_trigger_observed: bool = False
    first_trigger_timestamp: datetime | None = None
    first_trigger_observation_id: str | None = None
    first_trigger_value: Decimal | None = None
    observed_point_count: int = 0
    detail: str = ""


def _point_breaches(
    point: PathPoint,
    level: Decimal,
    direction: BarrierDirection,
    *,
    inclusive_touch: bool,
) -> bool:
    if direction is BarrierDirection.UP:
        return point.value >= level if inclusive_touch else point.value > level
    return point.value <= level if inclusive_touch else point.value < level


def evaluate_barrier_monitoring(
    path: ObservationPath,
    *,
    barrier_level: Decimal | int | str,
    direction: BarrierDirection | str,
    required_monitoring_mode: MonitoringMode | str = MonitoringMode.CONTINUOUS,
    inclusive_touch: bool = True,
) -> BarrierMonitoringResult:
    """Evaluate a barrier condition along ``path`` without ever overclaiming non-breach on sparse/hypothetical data."""
    if not isinstance(path, ObservationPath):
        raise TypeError("path must be an ObservationPath")
    lvl = _exact_decimal(barrier_level, "barrier_level")
    b_dir = direction if isinstance(direction, BarrierDirection) else BarrierDirection(str(direction).strip().lower())
    req_mode = (
        required_monitoring_mode
        if isinstance(required_monitoring_mode, MonitoringMode)
        else MonitoringMode(str(required_monitoring_mode).strip().lower())
    )

    if not path.points:
        return BarrierMonitoringResult(
            path_id=path.path_id,
            path_category=path.category,
            barrier_level=lvl,
            direction=b_dir,
            required_monitoring_mode=req_mode,
            path_sampling_density=path.sampling_density,
            outcome=BarrierMonitoringOutcome.INDETERMINATE,
            is_confirmed_realised=False,
            observed_point_count=0,
            detail="No observations available along path",
        )

    realised_breaches = [
        p for p in path.points if p.is_realised and _point_breaches(p, lvl, b_dir, inclusive_touch=inclusive_touch)
    ]
    if realised_breaches:
        first = realised_breaches[0]
        return BarrierMonitoringResult(
            path_id=path.path_id,
            path_category=path.category,
            barrier_level=lvl,
            direction=b_dir,
            required_monitoring_mode=req_mode,
            path_sampling_density=path.sampling_density,
            outcome=BarrierMonitoringOutcome.CONFIRMED_TRIGGERED,
            is_confirmed_realised=True,
            first_trigger_timestamp=first.timestamp,
            first_trigger_observation_id=first.observation_id,
            first_trigger_value=first.value,
            observed_point_count=len(path.points),
            detail="Confirmed realised observation breached barrier level",
        )

    # Check if a hypothetical/forecast/simulated point breached the barrier
    hyp_breaches = [
        p for p in path.points if not p.is_realised and _point_breaches(p, lvl, b_dir, inclusive_touch=inclusive_touch)
    ]
    if not path.is_realised_only:
        first_hyp = hyp_breaches[0] if hyp_breaches else None
        return BarrierMonitoringResult(
            path_id=path.path_id,
            path_category=path.category,
            barrier_level=lvl,
            direction=b_dir,
            required_monitoring_mode=req_mode,
            path_sampling_density=path.sampling_density,
            outcome=BarrierMonitoringOutcome.INDETERMINATE,
            is_confirmed_realised=False,
            hypothetical_trigger_observed=(first_hyp is not None),
            first_trigger_timestamp=first_hyp.timestamp if first_hyp else None,
            first_trigger_observation_id=first_hyp.observation_id if first_hyp else None,
            first_trigger_value=first_hyp.value if first_hyp else None,
            observed_point_count=len(path.points),
            detail=(
                "Path contains forecast/scenario/simulated points; hypothetical trigger status "
                "cannot be treated as a confirmed realised barrier event"
            ),
        )

    # All points are realised and NONE breached the barrier
    if req_mode is MonitoringMode.CONTINUOUS:
        if path.is_continuous_verified:
            return BarrierMonitoringResult(
                path_id=path.path_id,
                path_category=path.category,
                barrier_level=lvl,
                direction=b_dir,
                required_monitoring_mode=req_mode,
                path_sampling_density=path.sampling_density,
                outcome=BarrierMonitoringOutcome.CONFIRMED_NOT_TRIGGERED,
                is_confirmed_realised=True,
                observed_point_count=len(path.points),
                detail="Complete verified continuous feed confirmed no barrier crossing",
            )
        return BarrierMonitoringResult(
            path_id=path.path_id,
            path_category=path.category,
            barrier_level=lvl,
            direction=b_dir,
            required_monitoring_mode=req_mode,
            path_sampling_density=path.sampling_density,
            outcome=BarrierMonitoringOutcome.NOT_TRIGGERED_AT_OBSERVED_POINTS,
            is_confirmed_realised=False,
            observed_point_count=len(path.points),
            detail=(
                "No observed point breached the barrier, but path is sparsely/partially observed "
                "and does not establish continuous non-crossing"
            ),
        )

    # Discrete / interval monitoring mode
    if path.is_complete:
        return BarrierMonitoringResult(
            path_id=path.path_id,
            path_category=path.category,
            barrier_level=lvl,
            direction=b_dir,
            required_monitoring_mode=req_mode,
            path_sampling_density=path.sampling_density,
            outcome=BarrierMonitoringOutcome.CONFIRMED_NOT_TRIGGERED,
            is_confirmed_realised=True,
            observed_point_count=len(path.points),
            detail="Complete discrete realised schedule confirmed no barrier breach",
        )

    return BarrierMonitoringResult(
        path_id=path.path_id,
        path_category=path.category,
        barrier_level=lvl,
        direction=b_dir,
        required_monitoring_mode=req_mode,
        path_sampling_density=path.sampling_density,
        outcome=BarrierMonitoringOutcome.NOT_TRIGGERED_AT_OBSERVED_POINTS,
        is_confirmed_realised=False,
        observed_point_count=len(path.points),
        detail="No observed point breached the barrier so far, but discrete path is incomplete",
    )
