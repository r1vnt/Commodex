"""Canonical serialisation and integrity-verified restoration of ObservationSnapshots (Section 41.2)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal
from typing import Any

from .fingerprints import verify_snapshot_fingerprints
from .immutable import seal_snapshot
from .snapshot import ObservationSnapshot
from .types import (
    SnapshotAvailabilityPolicy,
    SnapshotDependencyEntry,
    SnapshotFingerprints,
    SnapshotIntegrityError,
    SnapshotObservableDefinition,
    SnapshotObservationEntry,
    SnapshotRequirementEntry,
    SnapshotTransformationEntry,
)

__all__ = (
    "serialize_snapshot",
    "snapshot_to_json",
    "restore_snapshot",
)


def serialize_snapshot(snapshot: ObservationSnapshot) -> dict[str, Any]:
    """Serialise ``snapshot`` into a deterministic JSON-compatible dictionary."""
    if not isinstance(snapshot, ObservationSnapshot):
        raise TypeError("snapshot must be an ObservationSnapshot")
    assert snapshot.fingerprints is not None
    return {
        "snapshot_id": snapshot.snapshot_id,
        "knowledge_time": snapshot.knowledge_time.isoformat(),
        "availability_policy": snapshot.availability_policy.to_dict(),
        "observable_definitions": [d.to_dict() for d in snapshot.observable_definitions],
        "observations": [o.to_dict() for o in snapshot.observations],
        "requirements": [r.to_dict() for r in snapshot.requirements],
        "provider_versions": dict(snapshot.provider_versions),
        "transformations": [t.to_dict() for t in snapshot.transformations],
        "dependencies": [d.to_dict() for d in snapshot.dependencies],
        "implementation_version": snapshot.implementation_version,
        "created_at": snapshot.created_at.isoformat() if snapshot.created_at is not None else None,
        "fingerprints": snapshot.fingerprints.to_dict(),
        "metadata": dict(snapshot.metadata),
    }


def snapshot_to_json(snapshot: ObservationSnapshot) -> str:
    """Serialise ``snapshot`` into canonical sorted JSON."""
    return json.dumps(serialize_snapshot(snapshot), sort_keys=True, separators=(",", ":"))


def restore_snapshot(
    payload: Mapping[str, Any] | str,
    *,
    verify_fingerprint: bool = True,
) -> ObservationSnapshot:
    """Restore an :class:`ObservationSnapshot` from dict or JSON and verify cryptographic integrity."""
    data = json.loads(payload) if isinstance(payload, str) else dict(payload)

    fps_raw = data.get("fingerprints")
    supplied_fps = (
        SnapshotFingerprints(
            definitions_fingerprint=fps_raw["definitions_fingerprint"],
            observations_fingerprint=fps_raw["observations_fingerprint"],
            requirements_fingerprint=fps_raw["requirements_fingerprint"],
            policy_fingerprint=fps_raw["policy_fingerprint"],
            providers_fingerprint=fps_raw["providers_fingerprint"],
            transformations_fingerprint=fps_raw["transformations_fingerprint"],
            dependencies_fingerprint=fps_raw["dependencies_fingerprint"],
            root_fingerprint=fps_raw["root_fingerprint"],
        )
        if fps_raw is not None
        else None
    )

    pol_raw = data["availability_policy"]
    policy = SnapshotAvailabilityPolicy(
        perspective=pol_raw["perspective"],
        knowledge_time_source=pol_raw["knowledge_time_source"],
        revision_policy=pol_raw["revision_policy"],
        missing_data_policy=pol_raw["missing_data_policy"],
    )

    defs = tuple(
        SnapshotObservableDefinition(
            observable_id=d["observable_id"],
            version=d["version"],
            observable_type=d.get("observable_type"),
            unit=d.get("unit"),
            currency=d.get("currency"),
            methodology_version=d.get("methodology_version"),
        )
        for d in data.get("observable_definitions", ())
    )
    obs = tuple(
        SnapshotObservationEntry(
            observation_id=o["observation_id"],
            observable_id=o["observable_id"],
            series_key=o["series_key"],
            value=Decimal(o["value"]) if o.get("value") is not None else None,
            unit=o.get("unit"),
            currency=o.get("currency"),
            revision_number=int(o["revision_number"]),
            status=o["status"],
            knowledge_time=datetime.fromisoformat(o["knowledge_time"]),
            provider_id=o.get("provider_id"),
        )
        for o in data.get("observations", ())
    )
    reqs = tuple(
        SnapshotRequirementEntry(
            requirement_id=r["requirement_id"],
            observable_id=r["observable_id"],
            observation_key=r["observation_key"],
            resolved_observation_id=r.get("resolved_observation_id"),
        )
        for r in data.get("requirements", ())
    )
    txs = tuple(
        SnapshotTransformationEntry(
            transformation_id=t["transformation_id"],
            operation_name=t["operation_name"],
            version=t["version"],
            parameters=t.get("parameters", {}),
        )
        for t in data.get("transformations", ())
    )
    deps = tuple(
        SnapshotDependencyEntry(
            dependent_observation_id=d["dependent_observation_id"],
            dependency_observation_id=d["dependency_observation_id"],
            dependency_role=d.get("dependency_role", "input"),
        )
        for d in data.get("dependencies", ())
    )

    snap = ObservationSnapshot(
        snapshot_id=data["snapshot_id"],
        knowledge_time=datetime.fromisoformat(data["knowledge_time"]),
        availability_policy=policy,
        observable_definitions=defs,
        observations=obs,
        requirements=reqs,
        provider_versions=data.get("provider_versions", {}),
        transformations=txs,
        dependencies=deps,
        implementation_version=data["implementation_version"],
        created_at=(
            datetime.fromisoformat(data["created_at"]) if data.get("created_at") is not None else None
        ),
        fingerprints=supplied_fps,
        metadata=data.get("metadata", {}),
    )

    if verify_fingerprint:
        if not verify_snapshot_fingerprints(snap):
            raise SnapshotIntegrityError(
                f"Restored snapshot {snap.snapshot_id!r} failed SHA-256 fingerprint verification (tampered payload)"
            )
        return seal_snapshot(snap)
    return snap
