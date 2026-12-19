"""Immutable deterministic ObservationSnapshot preserving all nine Section 41.2 components."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from .fingerprints import compute_snapshot_fingerprints
from .types import (
    SnapshotAvailabilityPolicy,
    SnapshotDependencyEntry,
    SnapshotFingerprints,
    SnapshotObservableDefinition,
    SnapshotObservationEntry,
    SnapshotRequirementEntry,
    SnapshotTransformationEntry,
    _freeze_meta,
    _opt_utc,
    _req_utc,
)

__all__ = ("ObservationSnapshot",)


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationSnapshot:
    """Sealed, deterministic snapshot of all observations and context required to reproduce a contractual payoff."""

    snapshot_id: str
    knowledge_time: datetime
    availability_policy: SnapshotAvailabilityPolicy = field(default_factory=SnapshotAvailabilityPolicy)
    observable_definitions: tuple[SnapshotObservableDefinition, ...] = ()
    observations: tuple[SnapshotObservationEntry, ...] = ()
    requirements: tuple[SnapshotRequirementEntry, ...] = ()
    provider_versions: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    transformations: tuple[SnapshotTransformationEntry, ...] = ()
    dependencies: tuple[SnapshotDependencyEntry, ...] = ()
    implementation_version: str
    created_at: datetime | None = None
    fingerprints: SnapshotFingerprints | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    _obs_by_id: Mapping[str, SnapshotObservationEntry] = field(
        init=False, repr=False, compare=False, default_factory=lambda: MappingProxyType({})
    )
    _defs_by_id: Mapping[str, SnapshotObservableDefinition] = field(
        init=False, repr=False, compare=False, default_factory=lambda: MappingProxyType({})
    )
    _obs_by_key: Mapping[tuple[str, str], SnapshotObservationEntry] = field(
        init=False, repr=False, compare=False, default_factory=lambda: MappingProxyType({})
    )

    def __post_init__(self) -> None:
        sid = _text(self.snapshot_id, "snapshot_id")
        kt = _req_utc(self.knowledge_time, "knowledge_time")
        if not isinstance(self.availability_policy, SnapshotAvailabilityPolicy):
            raise TypeError("availability_policy must be a SnapshotAvailabilityPolicy")
        impl = _text(self.implementation_version, "implementation_version")
        created = _opt_utc(self.created_at, "created_at")

        defs = tuple(sorted(self.observable_definitions, key=lambda d: (d.observable_id, d.version)))
        obs = tuple(sorted(self.observations, key=lambda o: (o.observable_id, o.series_key, o.observation_id)))
        reqs = tuple(sorted(self.requirements, key=lambda r: r.requirement_id))
        provs = MappingProxyType(
            dict(
                sorted(
                    (_text(k, "provider_id"), _text(v, "provider_version"))
                    for k, v in (self.provider_versions or {}).items()
                )
            )
        )
        txs = tuple(sorted(self.transformations, key=lambda t: (t.transformation_id, t.version)))
        deps = tuple(
            sorted(
                self.dependencies,
                key=lambda d: (d.dependent_observation_id, d.dependency_observation_id, d.dependency_role),
            )
        )
        meta = _freeze_meta(self.metadata)

        computed_fps = compute_snapshot_fingerprints(
            observable_definitions=defs,
            observations=obs,
            requirements=reqs,
            knowledge_time=kt,
            availability_policy=self.availability_policy,
            provider_versions=provs,
            transformations=txs,
            dependencies=deps,
            implementation_version=impl,
        )

        object.__setattr__(self, "snapshot_id", sid)
        object.__setattr__(self, "knowledge_time", kt)
        object.__setattr__(self, "observable_definitions", defs)
        object.__setattr__(self, "observations", obs)
        object.__setattr__(self, "requirements", reqs)
        object.__setattr__(self, "provider_versions", provs)
        object.__setattr__(self, "transformations", txs)
        object.__setattr__(self, "dependencies", deps)
        object.__setattr__(self, "implementation_version", impl)
        object.__setattr__(self, "created_at", created)
        object.__setattr__(
            self,
            "fingerprints",
            self.fingerprints if self.fingerprints is not None else computed_fps,
        )
        object.__setattr__(self, "metadata", meta)
        object.__setattr__(self, "_obs_by_id", MappingProxyType({o.observation_id: o for o in obs}))
        object.__setattr__(self, "_defs_by_id", MappingProxyType({d.observable_id: d for d in defs}))
        object.__setattr__(self, "_obs_by_key", MappingProxyType({(o.observable_id, o.series_key): o for o in obs}))

    @property
    def root_fingerprint(self) -> str:
        assert self.fingerprints is not None
        return self.fingerprints.root_fingerprint

    def get_observation(self, observation_id: str) -> SnapshotObservationEntry | None:
        """O(1) immutable lookup by observation_id."""
        return self._obs_by_id.get(observation_id)

    def get_observation_by_key(self, observable_id: str, series_key: str) -> SnapshotObservationEntry | None:
        """O(1) immutable lookup by ``(observable_id, series_key)``."""
        return self._obs_by_key.get((observable_id, series_key))

    def get_definition(self, observable_id: str) -> SnapshotObservableDefinition | None:
        """O(1) immutable lookup by observable_id."""
        return self._defs_by_id.get(observable_id)
