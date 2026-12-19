"""Next-observation alignment requiring explicit look-ahead authorisation (Section 38.1)."""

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

__all__ = ("align_next",)


def align_next(
    target_timestamps: Sequence[datetime | UTCTimestamp],
    observations: Sequence[AlignableObservation],
    *,
    allow_lookahead: bool = False,
    as_of: datetime | UTCTimestamp | None = None,
    max_lookahead: timedelta | None = None,
    inclusive: bool = True,
) -> AlignmentResult:
    """Select the earliest following eligible observation — requires explicit ``allow_lookahead=True`` (Section 38.1).

    Even when ``allow_lookahead=True``, if ``as_of`` is supplied, observations whose
    ``knowledge_time > as_of`` remain excluded.
    """
    if not allow_lookahead:
        raise ValueError(
            "align_next requires explicit allow_lookahead=True because matching a following "
            "observation introduces look-ahead relative to the target timestamp"
        )
    cutoff = _req_utc(as_of, "as_of") if as_of is not None else None
    lookahead = _non_negative_timedelta(max_lookahead, "max_lookahead") if max_lookahead is not None else None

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
            if (o.observed_at >= t if inclusive else o.observed_at > t)
            and (cutoff is None or o.knowledge_time <= cutoff)
        ]
        if not cands:
            matches.append(
                AlignmentMatch(
                    target_key=key,
                    target_timestamp=t,
                    status=AlignmentStatus.UNMATCHED,
                    method=AlignmentMethod.NEXT,
                    reason="No eligible following observation",
                )
            )
            unmatched.append(key)
            continue

        chosen = min(cands, key=lambda o: (o.observed_at, o.knowledge_time, o.observation_id))
        diff = chosen.observed_at - t
        if lookahead is not None and diff > lookahead:
            matches.append(
                AlignmentMatch(
                    target_key=key,
                    target_timestamp=t,
                    status=AlignmentStatus.TOLERANCE_EXCEEDED,
                    method=AlignmentMethod.NEXT,
                    time_difference=diff,
                    time_difference_seconds=_timedelta_seconds(diff),
                    reason=f"Following observation exceeds max_lookahead ({lookahead})",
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
                method=AlignmentMethod.NEXT,
                time_difference=diff,
                time_difference_seconds=_timedelta_seconds(diff),
                reason="Matched authorised following observation",
            )
        )

    m_tuple = tuple(matches)
    return AlignmentResult(
        method=AlignmentMethod.NEXT,
        as_of=cutoff,
        matches=m_tuple,
        unmatched_target_keys=tuple(unmatched),
        diagnostics=_build_diagnostics(
            AlignmentMethod.NEXT,
            m_tuple,
            warnings=("Next-observation alignment authorised with allow_lookahead=True",),
        ),
    )
