"""Stateless in-memory historical query execution (Section 41.1)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ..enums import ObservationStatus, RevisionPolicy
from .point_in_time import get_series_as_of
from .types import HistoricalObservation, _opt_date, _opt_text, _opt_utc

__all__ = (
    "HistoricalQuerySpec",
    "execute_historical_query",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class HistoricalQuerySpec:
    """Declarative historical query over externally supplied observations."""

    observable_reference: str | None = None
    as_of: datetime | None = None
    start_date: date | None = None
    end_date: date | None = None
    revision_policy: RevisionPolicy | str = RevisionPolicy.LATEST_AVAILABLE
    version: str | None = None
    statuses: tuple[ObservationStatus, ...] = ()
    include_withdrawn: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "observable_reference", _opt_text(self.observable_reference, "observable_reference"))
        object.__setattr__(self, "as_of", _opt_utc(self.as_of, "as_of"))
        sd = _opt_date(self.start_date, "start_date")
        ed = _opt_date(self.end_date, "end_date")
        if sd is not None and ed is not None and ed < sd:
            raise ValueError("end_date cannot precede start_date")
        object.__setattr__(self, "start_date", sd)
        object.__setattr__(self, "end_date", ed)
        pol = (
            self.revision_policy
            if isinstance(self.revision_policy, RevisionPolicy)
            else RevisionPolicy(str(self.revision_policy))
        )
        object.__setattr__(self, "revision_policy", pol)
        object.__setattr__(self, "version", _opt_text(self.version, "version"))
        object.__setattr__(
            self,
            "statuses",
            tuple(s if isinstance(s, ObservationStatus) else ObservationStatus(str(s)) for s in self.statuses),
        )


def execute_historical_query(
    observations: Iterable[HistoricalObservation],
    query: HistoricalQuerySpec,
) -> tuple[HistoricalObservation, ...]:
    """Execute a :class:`HistoricalQuerySpec` against ``observations``."""
    if not isinstance(query, HistoricalQuerySpec):
        raise TypeError("query must be a HistoricalQuerySpec")

    filtered: list[HistoricalObservation] = []
    for o in observations:
        if not isinstance(o, HistoricalObservation):
            raise TypeError("All observations must be HistoricalObservation instances")
        if query.observable_reference is not None and o.observable_reference != query.observable_reference:
            continue
        if query.version is not None and o.version != query.version:
            continue
        if query.start_date is not None and (o.reference_date is None or o.reference_date < query.start_date):
            continue
        if query.end_date is not None and (o.reference_date is None or o.reference_date > query.end_date):
            continue
        if query.statuses and o.status not in query.statuses:
            continue
        filtered.append(o)

    if query.as_of is not None:
        return get_series_as_of(
            filtered,
            as_of=query.as_of,
            observable_reference=query.observable_reference,
            revision_policy=query.revision_policy,
            include_withdrawn=query.include_withdrawn,
        )

    if not query.include_withdrawn:
        filtered = [o for o in filtered if not o.is_withdrawn]
    return tuple(sorted(filtered, key=lambda o: (o.series_key, o.revision_number, o.observation_id)))
