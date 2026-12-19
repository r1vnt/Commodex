"""Deterministic SHA-256 content fingerprinting for observation snapshots (Section 41.2)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from .types import (
    SnapshotAvailabilityPolicy,
    SnapshotDependencyEntry,
    SnapshotFingerprints,
    SnapshotObservableDefinition,
    SnapshotObservationEntry,
    SnapshotRequirementEntry,
    SnapshotTransformationEntry,
)

__all__ = (
    "compute_snapshot_fingerprints",
    "verify_snapshot_fingerprints",
)


def _sha256_canonical(obj: Any) -> str:
    canonical = json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_snapshot_fingerprints(
    *,
    observable_definitions: Sequence[SnapshotObservableDefinition],
    observations: Sequence[SnapshotObservationEntry],
    requirements: Sequence[SnapshotRequirementEntry],
    knowledge_time: datetime,
    availability_policy: SnapshotAvailabilityPolicy,
    provider_versions: Mapping[str, str],
    transformations: Sequence[SnapshotTransformationEntry],
    dependencies: Sequence[SnapshotDependencyEntry],
    implementation_version: str,
) -> SnapshotFingerprints:
    """Compute canonical, order-independent component and root SHA-256 fingerprints."""
    defs_fp = _sha256_canonical(
        [d.to_dict() for d in sorted(observable_definitions, key=lambda x: (x.observable_id, x.version))]
    )
    obs_fp = _sha256_canonical(
        [o.to_dict() for o in sorted(observations, key=lambda x: (x.observable_id, x.series_key, x.observation_id))]
    )
    reqs_fp = _sha256_canonical(
        [r.to_dict() for r in sorted(requirements, key=lambda x: x.requirement_id)]
    )
    pol_fp = _sha256_canonical(
        {
            "knowledge_time": knowledge_time.isoformat(),
            "availability_policy": availability_policy.to_dict(),
            "implementation_version": implementation_version,
        }
    )
    prov_fp = _sha256_canonical(dict(sorted(provider_versions.items())))
    tx_fp = _sha256_canonical(
        [t.to_dict() for t in sorted(transformations, key=lambda x: (x.transformation_id, x.version))]
    )
    dep_fp = _sha256_canonical(
        [
            d.to_dict()
            for d in sorted(
                dependencies,
                key=lambda x: (x.dependent_observation_id, x.dependency_observation_id, x.dependency_role),
            )
        ]
    )
    root_fp = _sha256_canonical(
        {
            "definitions": defs_fp,
            "observations": obs_fp,
            "requirements": reqs_fp,
            "policy": pol_fp,
            "providers": prov_fp,
            "transformations": tx_fp,
            "dependencies": dep_fp,
        }
    )
    return SnapshotFingerprints(
        definitions_fingerprint=defs_fp,
        observations_fingerprint=obs_fp,
        requirements_fingerprint=reqs_fp,
        policy_fingerprint=pol_fp,
        providers_fingerprint=prov_fp,
        transformations_fingerprint=tx_fp,
        dependencies_fingerprint=dep_fp,
        root_fingerprint=root_fp,
    )


def verify_snapshot_fingerprints(snapshot: Any) -> bool:
    """Recompute fingerprints for ``snapshot`` and return True iff all component and root hashes match."""
    expected = compute_snapshot_fingerprints(
        observable_definitions=snapshot.observable_definitions,
        observations=snapshot.observations,
        requirements=snapshot.requirements,
        knowledge_time=snapshot.knowledge_time,
        availability_policy=snapshot.availability_policy,
        provider_versions=snapshot.provider_versions,
        transformations=snapshot.transformations,
        dependencies=snapshot.dependencies,
        implementation_version=snapshot.implementation_version,
    )
    return snapshot.fingerprints == expected
