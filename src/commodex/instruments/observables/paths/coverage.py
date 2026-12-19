"""Path coverage calculations comparing observed span/counts against required windows (Section 34)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ....core.calendar.durations import elapsed_hours
from .types import ObservationPath

__all__ = (
    "PathCoverageReport",
    "compute_path_coverage",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


@dataclass(frozen=True, slots=True, kw_only=True)
class PathCoverageReport:
    """Coverage summary for an :class:`ObservationPath`."""

    path_id: str
    observed_count: int
    expected_count: int | None
    count_coverage_ratio: Decimal | None
    time_span_coverage_ratio: Decimal | None
    realised_point_count: int
    non_realised_point_count: int
    is_complete: bool


def compute_path_coverage(
    path: ObservationPath,
    *,
    expected_count: int | None = None,
) -> PathCoverageReport:
    """Compute count and time-span coverage metrics for ``path``."""
    if not isinstance(path, ObservationPath):
        raise TypeError("path must be an ObservationPath")

    obs_cnt = len(path.points)
    real_cnt = sum(1 for p in path.points if p.is_realised)
    non_real_cnt = obs_cnt - real_cnt

    count_ratio: Decimal | None = None
    if expected_count is not None:
        if expected_count <= 0:
            raise ValueError("expected_count must be positive")
        count_ratio = min(_ONE, Decimal(obs_cnt) / Decimal(expected_count))

    time_ratio: Decimal | None = None
    if path.required_window is not None:
        req_hrs = elapsed_hours(path.required_window.start, path.required_window.end, as_decimal=True)
        if obs_cnt >= 2 and req_hrs > _ZERO:
            cov_start = max(path.required_window.start, path.points[0].timestamp)
            cov_end = min(path.required_window.end, path.points[-1].timestamp)
            cov_hrs = elapsed_hours(cov_start, cov_end, as_decimal=True) if cov_end > cov_start else _ZERO
            time_ratio = min(_ONE, cov_hrs / req_hrs)
        else:
            time_ratio = _ZERO

    return PathCoverageReport(
        path_id=path.path_id,
        observed_count=obs_cnt,
        expected_count=expected_count,
        count_coverage_ratio=count_ratio,
        time_span_coverage_ratio=time_ratio,
        realised_point_count=real_cnt,
        non_realised_point_count=non_real_cnt,
        is_complete=path.is_complete,
    )
