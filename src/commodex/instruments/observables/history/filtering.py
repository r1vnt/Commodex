"""Functional filtering helpers over historical observation sequences (Section 41.1)."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ..enums import ObservationStatus
from .types import HistoricalObservation, _opt_date, _req_utc

__all__ = ("filter_historical_observations",)


def filter_historical_observations(
    observations: Iterable[HistoricalObservation],
    *,
    observable_reference: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    as_of: datetime | UTCTimestamp | None = None,
    statuses: Sequence[ObservationStatus | str] | None = None,
    source_reference: str | None = None,
    exclude_withdrawn: bool = False,
) -> tuple[HistoricalObservation, ...]:
    """Filter historical observations across reference, date range, knowledge cutoff, status, and source."""
    sd = _opt_date(start_date, "start_date")
    ed = _opt_date(end_date, "end_date")
    cutoff = _req_utc(as_of, "as_of") if as_of is not None else None
    allowed_statuses = (
        frozenset(s if isinstance(s, ObservationStatus) else ObservationStatus(str(s)) for s in statuses)
        if statuses is not None
        else None
    )

    out: list[HistoricalObservation] = []
    for o in observations:
        if not isinstance(o, HistoricalObservation):
            raise TypeError("All observations must be HistoricalObservation instances")
        if observable_reference is not None and o.observable_reference != observable_reference:
            continue
        if sd is not None and (o.reference_date is None or o.reference_date < sd):
            continue
        if ed is not None and (o.reference_date is None or o.reference_date > ed):
            continue
        if cutoff is not None and o.knowledge_time > cutoff:
            continue
        if allowed_statuses is not None and o.status not in allowed_statuses:
            continue
        if source_reference is not None and o.source_reference != source_reference:
            continue
        if exclude_withdrawn and o.is_withdrawn:
            continue
        out.append(o)
    return tuple(out)
