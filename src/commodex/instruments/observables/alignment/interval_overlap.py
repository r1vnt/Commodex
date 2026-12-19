"""Interval-overlap alignment with exact Decimal overlap ratios (Section 38.1 & 38.3)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ..types import ObservationWindow
from .types import (
    AlignableObservation,
    AlignmentMatch,
    AlignmentMethod,
    AlignmentResult,
    AlignmentStatus,
    _build_diagnostics,
    _exact_decimal,
    _req_utc,
    _timedelta_seconds,
)

__all__ = ("align_by_interval_overlap",)

_ZERO = Decimal("0")
_ONE = Decimal("1")


def _obs_interval(obs: AlignableObservation) -> tuple[datetime, datetime] | None:
    if obs.interval is not None and isinstance(obs.interval.start, datetime) and isinstance(obs.interval.end, datetime):
        return (_req_utc(obs.interval.start, "interval.start"), _req_utc(obs.interval.end, "interval.end"))
    if obs.delivery_start is not None and obs.delivery_end is not None:
        return (obs.delivery_start, obs.delivery_end)
    return None


def align_by_interval_overlap(
    target_intervals: Sequence[ObservationWindow],
    observations: Sequence[AlignableObservation],
    *,
    min_overlap_ratio: Decimal | int | str = _ONE,
    as_of: datetime | UTCTimestamp | None = None,
) -> AlignmentResult:
    """Align observations whose interval overlaps each target interval by at least ``min_overlap_ratio``."""
    min_ratio = _exact_decimal(min_overlap_ratio, "min_overlap_ratio")
    if min_ratio <= _ZERO or min_ratio > _ONE:
        raise ValueError("min_overlap_ratio must lie in (0, 1]")
    cutoff = _req_utc(as_of, "as_of") if as_of is not None else None
    obs_seq = tuple(observations)

    matches: list[AlignmentMatch] = []
    unmatched: list[str] = []

    for win in target_intervals:
        if not isinstance(win, ObservationWindow):
            raise TypeError("All target_intervals must be ObservationWindow instances")
        if not isinstance(win.start, datetime) or not isinstance(win.end, datetime):
            raise TypeError("target_intervals must have timezone-aware datetime bounds")
        t_start = _req_utc(win.start, "win.start")
        t_end = _req_utc(win.end, "win.end")
        t_secs = _timedelta_seconds(t_end - t_start)
        key = f"{t_start.isoformat()}..{t_end.isoformat()}"

        scored: list[tuple[Decimal, AlignableObservation]] = []
        had_lookahead = False
        for o in obs_seq:
            bounds = _obs_interval(o)
            if bounds is None:
                continue
            ov_start = max(t_start, bounds[0])
            ov_end = min(t_end, bounds[1])
            if ov_end <= ov_start:
                continue
            ratio = _timedelta_seconds(ov_end - ov_start) / t_secs
            if ratio < min_ratio:
                continue
            if cutoff is not None and o.knowledge_time > cutoff:
                had_lookahead = True
                continue
            scored.append((ratio, o))

        if not scored:
            status = AlignmentStatus.EXCLUDED_LOOKAHEAD if had_lookahead else AlignmentStatus.UNMATCHED
            matches.append(
                AlignmentMatch(
                    target_key=key,
                    target_timestamp=t_start,
                    status=status,
                    method=AlignmentMethod.INTERVAL_OVERLAP,
                    reason=(
                        "Overlapping interval observation became available after as_of"
                        if had_lookahead
                        else f"No observation overlapping target interval by >= {min_ratio}"
                    ),
                )
            )
            unmatched.append(key)
            continue

        best_ratio, chosen = max(scored, key=lambda pair: (pair[0], pair[1].knowledge_time, pair[1].observation_id))
        matches.append(
            AlignmentMatch(
                target_key=key,
                target_timestamp=t_start,
                matched_observation=chosen,
                status=AlignmentStatus.MATCHED,
                method=AlignmentMethod.INTERVAL_OVERLAP,
                overlap_ratio=best_ratio,
                reason=f"Matched with interval overlap ratio {best_ratio}",
            )
        )

    m_tuple = tuple(matches)
    return AlignmentResult(
        method=AlignmentMethod.INTERVAL_OVERLAP,
        as_of=cutoff,
        matches=m_tuple,
        unmatched_target_keys=tuple(unmatched),
        diagnostics=_build_diagnostics(AlignmentMethod.INTERVAL_OVERLAP, m_tuple),
    )
