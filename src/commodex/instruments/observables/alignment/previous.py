"""Previous eligible observation alignment (Section 38.1)."""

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

__all__ = ("align_previous",)


def align_previous(
    target_timestamps: Sequence[datetime | UTCTimestamp],
    observations: Sequence[AlignableObservation],
    *,
    as_of: datetime | UTCTimestamp | None = None,
    max_lookback: timedelta | None = None,
    inclusive: bool = True,
) -> AlignmentResult:
    """Select the most recent preceding observation (``<= t`` if ``inclusive`` else ``< t``)."""
    cutoff = _req_utc(as_of, "as_of") if as_of is not None else None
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

        cands = [
            o
            for o in obs_seq
            if (o.observed_at <= t if inclusive else o.observed_at < t)
            and (cutoff is None or o.knowledge_time <= cutoff)
        ]
        if not cands:
            matches.append(
                AlignmentMatch(
                    target_key=key,
                    target_timestamp=t,
                    status=AlignmentStatus.UNMATCHED,
                    method=AlignmentMethod.PREVIOUS,
                    reason="No eligible preceding observation",
                )
            )
            unmatched.append(key)
            continue

        chosen = max(cands, key=lambda o: (o.observed_at, o.knowledge_time, o.observation_id))
        diff = chosen.observed_at - t
        if lookback is not None and (-diff) > lookback:
            matches.append(
                AlignmentMatch(
                    target_key=key,
                    target_timestamp=t,
                    status=AlignmentStatus.TOLERANCE_EXCEEDED,
                    method=AlignmentMethod.PREVIOUS,
                    time_difference=diff,
                    time_difference_seconds=_timedelta_seconds(diff),
                    reason=f"Preceding observation exceeds max_lookback ({lookback})",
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
                method=AlignmentMethod.PREVIOUS,
                time_difference=diff,
                time_difference_seconds=_timedelta_seconds(diff),
                reason="Matched preceding observation",
            )
        )

    m_tuple = tuple(matches)
    return AlignmentResult(
        method=AlignmentMethod.PREVIOUS,
        as_of=cutoff,
        matches=m_tuple,
        unmatched_target_keys=tuple(unmatched),
        diagnostics=_build_diagnostics(AlignmentMethod.PREVIOUS, m_tuple),
    )
