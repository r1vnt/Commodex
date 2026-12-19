"""Nearest-timestamp alignment with explicit tolerance and look-ahead guard (Section 38.1)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta

from ....core.calendar.types import UTCTimestamp
from .tolerance import TimestampTolerance, is_within_tolerance
from .types import (
    AlignableObservation,
    AlignmentMatch,
    AlignmentMethod,
    AlignmentResult,
    AlignmentStatus,
    _build_diagnostics,
    _req_utc,
    _timedelta_seconds,
)

__all__ = ("align_nearest",)


def align_nearest(
    target_timestamps: Sequence[datetime | UTCTimestamp],
    observations: Sequence[AlignableObservation],
    *,
    tolerance: TimestampTolerance | None = None,
    allow_future: bool = False,
    as_of: datetime | UTCTimestamp | None = None,
    tie_breaker: str = "previous",
) -> AlignmentResult:
    """Select the closest eligible observation in time (``allow_future=False`` by default)."""
    if tie_breaker not in ("previous", "next"):
        raise ValueError("tie_breaker must be 'previous' or 'next'")
    cutoff = _req_utc(as_of, "as_of") if as_of is not None else None
    eff_tol = (
        tolerance
        if tolerance is not None
        else TimestampTolerance(allow_future=allow_future)
    )
    if tolerance is not None and allow_future and not tolerance.allow_future:
        eff_tol = TimestampTolerance(
            max_backward=tolerance.max_backward,
            max_forward=tolerance.max_forward,
            max_absolute=tolerance.max_absolute,
            allow_future=True,
        )

    obs_seq = tuple(observations)
    for o in obs_seq:
        if not isinstance(o, AlignableObservation):
            raise TypeError("All observations must be AlignableObservation instances")

    matches: list[AlignmentMatch] = []
    unmatched: list[str] = []

    for raw_t in target_timestamps:
        t = _req_utc(raw_t, "target_timestamp")
        key = t.isoformat()

        known = [o for o in obs_seq if cutoff is None or o.knowledge_time <= cutoff]
        if not known:
            matches.append(
                AlignmentMatch(
                    target_key=key,
                    target_timestamp=t,
                    status=AlignmentStatus.EXCLUDED_LOOKAHEAD if obs_seq else AlignmentStatus.UNMATCHED,
                    method=AlignmentMethod.NEAREST,
                    reason="No observations available on or before as_of",
                )
            )
            unmatched.append(key)
            continue

        eligible = [o for o in known if is_within_tolerance(t, o.observed_at, eff_tol)]
        if not eligible:
            matches.append(
                AlignmentMatch(
                    target_key=key,
                    target_timestamp=t,
                    status=AlignmentStatus.TOLERANCE_EXCEEDED,
                    method=AlignmentMethod.NEAREST,
                    reason="No observation within configured TimestampTolerance",
                )
            )
            unmatched.append(key)
            continue

        def _rank(o: AlignableObservation) -> tuple[timedelta, int, str]:
            d = o.observed_at - t
            pref = 0 if ((d <= timedelta(0)) == (tie_breaker == "previous")) else 1
            return (abs(d), pref, o.observation_id)

        chosen = min(eligible, key=_rank)
        diff = chosen.observed_at - t
        matches.append(
            AlignmentMatch(
                target_key=key,
                target_timestamp=t,
                matched_observation=chosen,
                status=AlignmentStatus.MATCHED,
                method=AlignmentMethod.NEAREST,
                time_difference=diff,
                time_difference_seconds=_timedelta_seconds(diff),
                reason="Matched nearest eligible observation",
            )
        )

    m_tuple = tuple(matches)
    return AlignmentResult(
        method=AlignmentMethod.NEAREST,
        as_of=cutoff,
        matches=m_tuple,
        unmatched_target_keys=tuple(unmatched),
        diagnostics=_build_diagnostics(AlignmentMethod.NEAREST, m_tuple),
    )
