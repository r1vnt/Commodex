"""Trading-session observation alignment (Section 38)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from .types import (
    AlignableObservation,
    AlignmentMatch,
    AlignmentMethod,
    AlignmentResult,
    AlignmentStatus,
    _build_diagnostics,
    _req_utc,
)

__all__ = (
    "TradingSessionWindow",
    "align_by_session",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class TradingSessionWindow:
    """Explicit UTC trading session window ``[start_utc, end_utc)``."""

    session_id: str
    start_utc: datetime
    end_utc: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "session_id", _text(self.session_id, "session_id"))
        s = _req_utc(self.start_utc, "start_utc")
        e = _req_utc(self.end_utc, "end_utc")
        if e <= s:
            raise ValueError("end_utc must be strictly after start_utc")
        object.__setattr__(self, "start_utc", s)
        object.__setattr__(self, "end_utc", e)


def align_by_session(
    sessions: Sequence[TradingSessionWindow],
    observations: Sequence[AlignableObservation],
    *,
    as_of: datetime | UTCTimestamp | None = None,
    selection: str = "latest",
) -> AlignmentResult:
    """Align observations belonging to each trading session (by explicit ``session_id`` or interval)."""
    if selection not in ("first", "latest"):
        raise ValueError("selection must be 'first' or 'latest'")
    cutoff = _req_utc(as_of, "as_of") if as_of is not None else None
    obs_seq = tuple(observations)

    matches: list[AlignmentMatch] = []
    unmatched: list[str] = []

    for sess in sessions:
        if not isinstance(sess, TradingSessionWindow):
            raise TypeError("All sessions must be TradingSessionWindow instances")
        in_sess = [
            o
            for o in obs_seq
            if (o.session_id == sess.session_id)
            or (o.session_id is None and sess.start_utc <= o.observed_at < sess.end_utc)
        ]
        if not in_sess:
            matches.append(
                AlignmentMatch(
                    target_key=sess.session_id,
                    target_timestamp=sess.end_utc,
                    status=AlignmentStatus.UNMATCHED,
                    method=AlignmentMethod.CALENDAR,
                    reason="No observation in trading session",
                )
            )
            unmatched.append(sess.session_id)
            continue

        eligible = [o for o in in_sess if cutoff is None or o.knowledge_time <= cutoff]
        if not eligible:
            matches.append(
                AlignmentMatch(
                    target_key=sess.session_id,
                    target_timestamp=sess.end_utc,
                    status=AlignmentStatus.EXCLUDED_LOOKAHEAD,
                    method=AlignmentMethod.CALENDAR,
                    reason="Session observation became available after as_of cutoff",
                )
            )
            unmatched.append(sess.session_id)
            continue

        chosen = (
            min(eligible, key=lambda o: (o.observed_at, o.observation_id))
            if selection == "first"
            else max(eligible, key=lambda o: (o.observed_at, o.knowledge_time, o.observation_id))
        )
        matches.append(
            AlignmentMatch(
                target_key=sess.session_id,
                target_timestamp=sess.end_utc,
                matched_observation=chosen,
                status=AlignmentStatus.MATCHED,
                method=AlignmentMethod.CALENDAR,
                reason=f"Matched {selection} observation in session {sess.session_id}",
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
