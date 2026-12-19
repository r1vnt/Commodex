"""Point-in-time as-of alignment eliminating look-ahead bias (Section 38.1, 38.2 & 38.3)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta

from ....core.calendar.types import UTCTimestamp
from .types import (
    AlignableObservation,
    AlignmentMatch,
    AlignmentMethod,
    AlignmentResult,
    AlignmentStatus,
    _build_diagnostics,
    _non_negative_timedelta,
    _req_utc,
    _timedelta_seconds,
)

__all__ = ("align_as_of",)


def align_as_of(
    target_timestamps: Sequence[datetime | UTCTimestamp],
    observations: Sequence[AlignableObservation],
    *,
    as_of: datetime | UTCTimestamp | None = None,
    max_lookback: timedelta | None = None,
) -> AlignmentResult:
    """Resolve the latest observation known on or before each target timestamp (and ``as_of`` if set) (Section 38.3).

    Guarantees no look-ahead bias: an observation with ``observed_at`` or
    ``knowledge_time`` strictly after ``min(target_timestamp, as_of)`` is never
    matched (e.g. a 15:10 carbon print cannot be used in a 15:06 valuation).
    """
    global_cutoff = _req_utc(as_of, "as_of") if as_of is not None else None
    lookback = _non_negative_timedelta(max_lookback, "max_lookback") if max_lookback is not None else None

    obs_seq = tuple(observations)
    for o in obs_seq:
        if not isinstance(o, AlignableObservation):
            raise TypeError("All observations must be AlignableObservation instances")

    matches: list[AlignmentMatch] = []
    unmatched: list[str] = []

    for raw_t in target_timestamps:
        t = _req_utc(raw_t, "target_timestamp")
        key = t.isoformat()
        effective_cutoff = min(t, global_cutoff) if global_cutoff is not None else t

        eligible = [
            o
            for o in obs_seq
            if o.observed_at <= effective_cutoff and o.knowledge_time <= effective_cutoff
        ]
        if not eligible:
            has_future = any(o.observed_at > effective_cutoff or o.knowledge_time > effective_cutoff for o in obs_seq)
            status = AlignmentStatus.EXCLUDED_LOOKAHEAD if has_future else AlignmentStatus.UNMATCHED
            matches.append(
                AlignmentMatch(
                    target_key=key,
                    target_timestamp=t,
                    status=status,
                    method=AlignmentMethod.AS_OF,
                    reason=(
                        "Only observations after effective point-in-time cutoff exist"
                        if has_future
                        else "No observations available"
                    ),
                )
            )
            unmatched.append(key)
            continue

        chosen = max(eligible, key=lambda o: (o.observed_at, o.knowledge_time, o.observation_id))
        diff = chosen.observed_at - t  # <= 0
        if lookback is not None and (-diff) > lookback:
            matches.append(
                AlignmentMatch(
                    target_key=key,
                    target_timestamp=t,
                    status=AlignmentStatus.TOLERANCE_EXCEEDED,
                    method=AlignmentMethod.AS_OF,
                    time_difference=diff,
                    time_difference_seconds=_timedelta_seconds(diff),
                    reason=f"Closest prior observation exceeds max_lookback ({lookback})",
                )
            )
            unmatched.append(key)
            continue

        matches.append(
            AlignmentMatch(
                target_key=key,
                target_timestamp=t,
                matched_observation=chosen,
                status=AlignmentStatus.MATCHED,
                method=AlignmentMethod.AS_OF,
                time_difference=diff,
                time_difference_seconds=_timedelta_seconds(diff),
                reason="Matched latest observation available as of cutoff",
            )
        )

    m_tuple = tuple(matches)
    return AlignmentResult(
        method=AlignmentMethod.AS_OF,
        as_of=global_cutoff,
        matches=m_tuple,
        unmatched_target_keys=tuple(unmatched),
        diagnostics=_build_diagnostics(AlignmentMethod.AS_OF, m_tuple),
    )
