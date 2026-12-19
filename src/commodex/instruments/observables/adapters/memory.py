"""Immutable in-memory records indexed by canonical observable and occurrence."""

from collections import defaultdict

from ..history.temporal import get_observation_history
from ..identifiers import normalise_observable_id
from ..resolution import _contract, _known
from ..types import ObservationContext
from .base import BaseObservationAdapter, _dated, _resolve
from .validation import validate_observations


class MemoryObservationAdapter(BaseObservationAdapter):
    def __init__(self, observations, *, provider_id="memory"):
        super().__init__(provider_id)
        self._records = validate_observations(observations)
        index = defaultdict(list)
        for item in self._records:
            index[normalise_observable_id(item.observable_id), item.observation_key].append(item)
        self._index = {key: tuple(values) for key, values in index.items()}

    def list_observations(self):
        return self._records

    def get_revisions(self, reference, *, key, context: ObservationContext):
        records = self._index.get((normalise_observable_id(reference.observation_id), key), ())
        version = reference.version or context.pinned_versions.get(reference.observation_id)
        candidates = (r for r in records if version is None or r.observable_reference.version == version)
        history = get_observation_history(candidates, as_of=context.as_of)
        if context.as_of is None:
            return history
        return tuple(r for r in history if _known(r) is not None and _known(r) <= context.as_of)

    def get_observation(self, requirement, *, context: ObservationContext):
        key = _dated(requirement).observation_key
        records = self.get_revisions(_contract(requirement).observable_reference, key=key, context=context)
        return _resolve(requirement, context, self.provider_id, observations=records)


InMemoryObservationAdapter = MemoryObservationAdapter
