"""Provide an immutable typed or sealed snapshot without accessing live sources."""

from ..snapshots.snapshot import ObservationSnapshot as SealedSnapshot
from ..types import ObservationSnapshot
from .base import BaseObservationAdapter, _dated, _resolve
from .validation import AdapterError


class SnapshotObservationAdapter(BaseObservationAdapter):
    def __init__(self, snapshot, *, provider_id="snapshot", series_keys=None):
        super().__init__(provider_id)
        if not isinstance(snapshot, (ObservationSnapshot, SealedSnapshot)):
            raise TypeError("Expected an observation snapshot")
        self._snapshot = snapshot
        self._series_keys = dict(series_keys or {})

    def get_snapshot(self, snapshot_id, *, context=None):
        if snapshot_id != self._snapshot.snapshot_id:
            return None
        if context and context.snapshot_id not in (None, snapshot_id):
            return None
        cutoff = (self._snapshot.as_of if isinstance(self._snapshot, ObservationSnapshot)
                  else self._snapshot.knowledge_time)
        if context and context.as_of and cutoff > context.as_of:
            raise AdapterError("Cannot expose a later snapshot at this cutoff")
        return self._snapshot

    def get_observation(self, requirement, *, context):
        key = _dated(requirement).observation_key
        return _resolve(requirement, context, self.provider_id, snapshot=self._snapshot,
                        series_key=self._series_keys.get(key))
