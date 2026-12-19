"""Fluent staged builder for constructing sealed ObservationSnapshots (Section 41.2)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from ....core.calendar.types import UTCTimestamp
from .snapshot import ObservationSnapshot
from .types import (
    SnapshotAvailabilityPolicy,
    SnapshotDependencyEntry,
    SnapshotObservableDefinition,
    SnapshotObservationEntry,
    SnapshotRequirementEntry,
    SnapshotTransformationEntry,
)

__all__ = ("ObservationSnapshotBuilder",)


class ObservationSnapshotBuilder:
    """Staged builder assembling all nine Section 41.2 components into a sealed :class:`ObservationSnapshot`."""

    def __init__(
        self,
        *,
        snapshot_id: str,
        knowledge_time: datetime | UTCTimestamp,
        implementation_version: str,
        availability_policy: SnapshotAvailabilityPolicy | None = None,
        created_at: datetime | UTCTimestamp | None = None,
    ) -> None:
        self._snapshot_id = snapshot_id
        self._knowledge_time = knowledge_time
        self._implementation_version = implementation_version
        self._availability_policy = availability_policy or SnapshotAvailabilityPolicy()
        self._created_at = created_at
        self._definitions: list[SnapshotObservableDefinition] = []
        self._observations: list[SnapshotObservationEntry] = []
        self._requirements: list[SnapshotRequirementEntry] = []
        self._provider_versions: dict[str, str] = {}
        self._transformations: list[SnapshotTransformationEntry] = []
        self._dependencies: list[SnapshotDependencyEntry] = []
        self._metadata: dict[str, Any] = {}

    def add_definition(self, definition: SnapshotObservableDefinition) -> ObservationSnapshotBuilder:
        self._definitions.append(definition)
        return self

    def add_observation(self, entry: SnapshotObservationEntry) -> ObservationSnapshotBuilder:
        self._observations.append(entry)
        return self

    def add_requirement(self, entry: SnapshotRequirementEntry) -> ObservationSnapshotBuilder:
        self._requirements.append(entry)
        return self

    def add_provider_version(self, provider_id: str, version: str) -> ObservationSnapshotBuilder:
        self._provider_versions[provider_id] = version
        return self

    def add_transformation(self, entry: SnapshotTransformationEntry) -> ObservationSnapshotBuilder:
        self._transformations.append(entry)
        return self

    def add_dependency(self, entry: SnapshotDependencyEntry) -> ObservationSnapshotBuilder:
        self._dependencies.append(entry)
        return self

    def with_metadata(self, metadata: Mapping[str, Any]) -> ObservationSnapshotBuilder:
        self._metadata.update(metadata)
        return self

    def build(self) -> ObservationSnapshot:
        """Materialise a sealed, canonically ordered, fingerprinted :class:`ObservationSnapshot`."""
        return ObservationSnapshot(
            snapshot_id=self._snapshot_id,
            knowledge_time=self._knowledge_time,  # type: ignore[arg-type]
            availability_policy=self._availability_policy,
            observable_definitions=tuple(self._definitions),
            observations=tuple(self._observations),
            requirements=tuple(self._requirements),
            provider_versions=dict(self._provider_versions),
            transformations=tuple(self._transformations),
            dependencies=tuple(self._dependencies),
            implementation_version=self._implementation_version,
            created_at=self._created_at,  # type: ignore[arg-type]
            metadata=dict(self._metadata),
        )
