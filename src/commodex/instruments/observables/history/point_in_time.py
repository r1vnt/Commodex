"""Point-in-time series reconstruction and first-available (ALFRED-style) series views (Section 41.1)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ..enums import ObservationStatus, RevisionPolicy
from .types import HistoricalObservation, _req_utc

__all__ = (
    "get_series_as_of",
    "get_first_available_series",
)


def get_series_as_of(
    observations: Iterable[HistoricalObservation],
    *,
    as_of: datetime | UTCTimestamp,
    observable_reference: str | None = None,
    revision_policy: RevisionPolicy | str = RevisionPolicy.LATEST_AVAILABLE,
    include_withdrawn: bool = False,
) -> tuple[HistoricalObservation, ...]:
    """Reconstruct the exact series known on or before ``as_of`` without look-ahead bias (Section 41.1)."""
    cutoff = _req_utc(as_of, "as_of")
    pol = revision_policy if isinstance(revision_policy, RevisionPolicy) else RevisionPolicy(str(revision_policy))

    grouped: dict[tuple[str, str], list[HistoricalObservation]] = {}
    for o in observations:
        if not isinstance(o, HistoricalObservation):
            raise TypeError("All observations must be HistoricalObservation instances")
        if observable_reference is not None and o.observable_reference != observable_reference:
            continue
        if o.knowledge_time > cutoff:
            continue
        grouped.setdefault((o.observable_reference, o.series_key), []).append(o)

    resolved: list[HistoricalObservation] = []
    for key in sorted(grouped.keys()):
        cands = sorted(grouped[key], key=lambda o: (o.revision_number, o.knowledge_time, o.observation_id))
        if pol is RevisionPolicy.FIRST_PUBLISHED:
            non_wd = [c for c in cands if not c.is_withdrawn]
            chosen = non_wd[0] if non_wd else (cands[0] if include_withdrawn else None)
        elif pol is RevisionPolicy.FINAL_ONLY:
            if cands[-1].is_withdrawn and not include_withdrawn:
                chosen = None
            else:
                finals = [
                    c for c in cands if c.status in (ObservationStatus.FINAL, ObservationStatus.CORRECTED)
                ]
                chosen = finals[-1] if finals else None
        else:
            # LATEST_AVAILABLE (or PINNED_REVISION fallback to latest known)
            latest = cands[-1]
            chosen = None if (latest.is_withdrawn and not include_withdrawn) else latest

        if chosen is not None:
            resolved.append(chosen)

    return tuple(resolved)


def get_first_available_series(
    observations: Iterable[HistoricalObservation],
    *,
    observable_reference: str | None = None,
    as_of: datetime | UTCTimestamp | None = None,
) -> tuple[HistoricalObservation, ...]:
    """Return the first-published (initial release) observation for every ``series_key`` (Section 41.1)."""
    cutoff = _req_utc(as_of, "as_of") if as_of is not None else None
    grouped: dict[tuple[str, str], list[HistoricalObservation]] = {}
    for o in observations:
        if not isinstance(o, HistoricalObservation):
            raise TypeError("All observations must be HistoricalObservation instances")
        if observable_reference is not None and o.observable_reference != observable_reference:
            continue
        if cutoff is not None and o.knowledge_time > cutoff:
            continue
        if o.is_withdrawn:
            continue
        grouped.setdefault((o.observable_reference, o.series_key), []).append(o)

    out: list[HistoricalObservation] = []
    for key in sorted(grouped.keys()):
        first = min(grouped[key], key=lambda o: (o.knowledge_time, o.revision_number, o.observation_id))
        out.append(first)
    return tuple(out)
