"""Revision history views across historical observations (Section 41.1)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from .temporal import get_observation_history
from .types import HistoricalObservation, _req_utc

__all__ = (
    "get_observation_history",
    "get_revision_history",
)


def get_revision_history(
    observations: Iterable[HistoricalObservation],
    *,
    observable_reference: str | None = None,
    series_key: str | None = None,
    as_of: datetime | UTCTimestamp | None = None,
) -> tuple[HistoricalObservation, ...]:
    """Return ordered revision history for a series or single ``series_key`` as of ``as_of`` (Section 41.1)."""
    cutoff = _req_utc(as_of, "as_of") if as_of is not None else None
    out: list[HistoricalObservation] = []
    for o in observations:
        if not isinstance(o, HistoricalObservation):
            raise TypeError("All observations must be HistoricalObservation instances")
        if observable_reference is not None and o.observable_reference != observable_reference:
            continue
        if series_key is not None and o.series_key != series_key:
            continue
        if cutoff is not None and o.knowledge_time > cutoff:
            continue
        out.append(o)
    return tuple(sorted(out, key=lambda o: (o.series_key, o.revision_number, o.knowledge_time, o.observation_id)))
