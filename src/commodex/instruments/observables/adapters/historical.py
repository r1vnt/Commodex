"""Versioned history supplied by callers, with explicit UTC cutoffs."""

from datetime import UTC, date, datetime

from ....core.calendar.types import UTCTimestamp
from ..identifiers import normalise_observable_id
from ..requirements import ObservationRequirement
from ..types import ObservationContext, ObservationSeries
from .memory import MemoryObservationAdapter


def _instant(value):
    if isinstance(value, datetime):
        return UTCTimestamp(value).value
    if type(value) is date:
        return datetime.combine(value, datetime.min.time(), UTC)
    raise TypeError("History boundaries must be dates or aware timestamps")


class HistoricalObservationAdapter(MemoryObservationAdapter):
    def __init__(self, observations, *, provider_id="historical"):
        super().__init__(observations, provider_id=provider_id)

    def get_observation_as_of(self, requirement, *, knowledge_time):
        return self.get_observation(requirement, context=ObservationContext(as_of=knowledge_time))

    def _keys(self, reference, start, end):
        """Select key starts in [start, end). Dates use midnight UTC for comparison."""
        start, end = _instant(start), _instant(end)
        if start > end:
            raise ValueError("Historical range is reversed")
        target = normalise_observable_id(reference.observation_id)
        for identity, key in self._index:
            if identity != target:
                continue
            if start <= _instant(key.start) < end:
                yield key

    def get_historical_observations(self, reference, *, start, end, context):
        return tuple(record for key in sorted(self._keys(reference, start, end), key=lambda k: _instant(k.start))
                     for record in self.get_revisions(reference, key=key, context=context))

    def get_series(self, reference, *, start, end, context):
        selected = []
        for key in sorted(self._keys(reference, start, end), key=lambda k: _instant(k.start)):
            req = ObservationRequirement(requirement_id="series", observable_reference=reference,
                                         observation_key=key)
            result = self.get_observation(req, context=context)
            if result.observation is not None:
                selected.append(result.observation)
        return ObservationSeries(observable_reference=selected[0].observable_reference if selected else reference,
                                 observations=tuple(selected))
