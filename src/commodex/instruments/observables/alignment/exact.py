"""Exact observation-key timestamp alignment (Section 38.1)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from .types import (
    AlignableObservation,
    AlignmentMatch,
    AlignmentMethod,
    AlignmentResult,
    AlignmentStatus,
    _build_diagnostics,
    _req_utc,
)

__all__ = ("align_exact",)


def align_exact(
    target_timestamps: Sequence[datetime | UTCTimestamp],
    observations: Sequence[AlignableObservation],
    *,
    as_of: datetime | UTCTimestamp | None = None,
) -> AlignmentResult:
    """Align observations strictly matching each target UTC timestamp, enforcing ``as_of`` knowledge cutoff."""
    cutoff = _req_utc(as_of, "as_of") if as_of is not None else None
    obs_seq = tuple(observations)
    for o in obs_seq:
        if not isinstance(o, AlignableObservation):
            raise TypeError("All observations must be AlignableObservation instances")

    by_ts: dict[datetime, list[AlignableObservation]] = {}
    for o in obs_seq:
        by_ts.setdefault(o.observed_at, []).append(o)

    matches: list[AlignmentMatch] = []
    unmatched: list[str] = []

    for raw_t in target_timestamps:
        t = _req_utc(raw_t, "target_timestamp")
        key = t.isoformat()
        cands = by_ts.get(t, [])
        if not cands:
            matches.append(
                AlignmentMatch(
                    target_key=key,
                    target_timestamp=t,
                    status=AlignmentStatus.UNMATCHED,
                    method=AlignmentMethod.EXACT,
                    reason="No observation at exact target timestamp",
                )
            )
            unmatched.append(key)
            continue

        eligible = [o for o in cands if cutoff is None or o.knowledge_time <= cutoff]
        if not eligible:
            matches.append(
                AlignmentMatch(
                    target_key=key,
                    target_timestamp=t,
                    status=AlignmentStatus.EXCLUDED_LOOKAHEAD,
                    method=AlignmentMethod.EXACT,
                    reason="Exact observation exists but became available after as_of cutoff",
                )
            )
            unmatched.append(key)
            continue

        chosen = max(eligible, key=lambda o: (o.knowledge_time, o.observation_id))
        matches.append(
            AlignmentMatch(
                target_key=key,
                target_timestamp=t,
                matched_observation=chosen,
                status=AlignmentStatus.MATCHED,
                method=AlignmentMethod.EXACT,
                time_difference=timedelta(0),
                time_difference_seconds=Decimal("0"),
                reason="Exact timestamp match",
            )
        )

    m_tuple = tuple(matches)
    return AlignmentResult(
        method=AlignmentMethod.EXACT,
        as_of=cutoff,
        matches=m_tuple,
        unmatched_target_keys=tuple(unmatched),
        diagnostics=_build_diagnostics(AlignmentMethod.EXACT, m_tuple),
    )
