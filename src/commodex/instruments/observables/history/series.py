"""In-memory historical series views (not a proprietary time-series database) (Section 41.1)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from ...specifications.identifiers import _text
from .types import HistoricalObservation, _opt_date

__all__ = (
    "HistoricalSeriesView",
    "get_series_history",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class HistoricalSeriesView:
    """Immutable in-memory historical view over externally supplied observations."""

    observable_reference: str
    observations: tuple[HistoricalObservation, ...]

    def __post_init__(self) -> None:
        oref = _text(self.observable_reference, "observable_reference")
        ordered = tuple(
            sorted(
                self.observations,
                key=lambda o: (o.series_key, o.revision_number, o.knowledge_time, o.observation_id),
            )
        )
        for o in ordered:
            if not isinstance(o, HistoricalObservation):
                raise TypeError("All observations must be HistoricalObservation instances")
            if o.observable_reference != oref:
                raise ValueError(
                    f"Observation {o.observation_id!r} belongs to {o.observable_reference!r}, expected {oref!r}"
                )
        object.__setattr__(self, "observable_reference", oref)
        object.__setattr__(self, "observations", ordered)

    @property
    def series_keys(self) -> tuple[str, ...]:
        return tuple(sorted({o.series_key for o in self.observations}))


def get_series_history(
    observations: Iterable[HistoricalObservation],
    *,
    observable_reference: str,
    start_date: date | None = None,
    end_date: date | None = None,
) -> HistoricalSeriesView:
    """Build a :class:`HistoricalSeriesView` for ``observable_reference`` over an optional date range (Section 41.1)."""
    oref = _text(observable_reference, "observable_reference")
    sd = _opt_date(start_date, "start_date")
    ed = _opt_date(end_date, "end_date")
    if sd is not None and ed is not None and ed < sd:
        raise ValueError("end_date cannot precede start_date")

    selected: list[HistoricalObservation] = []
    for o in observations:
        if not isinstance(o, HistoricalObservation):
            raise TypeError("All observations must be HistoricalObservation instances")
        if o.observable_reference != oref:
            continue
        if sd is not None and (o.reference_date is None or o.reference_date < sd):
            continue
        if ed is not None and (o.reference_date is None or o.reference_date > ed):
            continue
        selected.append(o)

    return HistoricalSeriesView(observable_reference=oref, observations=tuple(selected))
