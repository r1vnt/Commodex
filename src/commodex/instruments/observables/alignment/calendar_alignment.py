"""Calendar and reference-date alignment with explicit knowledge-time awareness (Section 38.1, 38.2 & 38.3).

Sharing the same civil ``reference_date`` does NOT imply simultaneous availability.
This module always respects ``as_of`` knowledge cutoffs and flags availability
spreads explicitly.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime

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

__all__ = ("align_by_reference_date",)


def align_by_reference_date(
    target_dates: Sequence[date],
    observations: Sequence[AlignableObservation],
    *,
    as_of: datetime | UTCTimestamp | None = None,
) -> AlignmentResult:
    """Align observations matching each civil ``reference_date`` while enforcing ``as_of`` (Section 38.3)."""
    cutoff = _req_utc(as_of, "as_of") if as_of is not None else None
    obs_seq = tuple(observations)
    for o in obs_seq:
        if not isinstance(o, AlignableObservation):
            raise TypeError("All observations must be AlignableObservation instances")

    by_date: dict[date, list[AlignableObservation]] = {}
    for o in obs_seq:
        if o.reference_date is not None:
            by_date.setdefault(o.reference_date, []).append(o)

    matches: list[AlignmentMatch] = []
    unmatched: list[str] = []

    for d in target_dates:
        if type(d) is not date:
            raise TypeError("All target_dates must be exact civil date instances")
        key = d.isoformat()
        cands = by_date.get(d, [])
        if not cands:
            matches.append(
                AlignmentMatch(
                    target_key=key,
                    target_date=d,
                    status=AlignmentStatus.UNMATCHED,
                    method=AlignmentMethod.CALENDAR,
                    reason="No observation matching reference_date",
                )
            )
            unmatched.append(key)
            continue

        eligible = [o for o in cands if cutoff is None or o.knowledge_time <= cutoff]
        if not eligible:
            matches.append(
                AlignmentMatch(
                    target_key=key,
                    target_date=d,
                    status=AlignmentStatus.EXCLUDED_LOOKAHEAD,
                    method=AlignmentMethod.CALENDAR,
                    reason="Observation shares reference_date but was not yet available at as_of",
                )
            )
            unmatched.append(key)
            continue

        chosen = max(eligible, key=lambda o: (o.knowledge_time, o.observed_at, o.observation_id))
        matches.append(
            AlignmentMatch(
                target_key=key,
                target_date=d,
                matched_observation=chosen,
                status=AlignmentStatus.MATCHED,
                method=AlignmentMethod.CALENDAR,
                reason="Matched by reference_date within knowledge cutoff",
            )
        )

    m_tuple = tuple(matches)
    return AlignmentResult(
        method=AlignmentMethod.CALENDAR,
        as_of=cutoff,
        matches=m_tuple,
        unmatched_target_keys=tuple(unmatched),
        diagnostics=_build_diagnostics(AlignmentMethod.CALENDAR, m_tuple),
    )
