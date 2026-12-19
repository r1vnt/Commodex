"""Immutability and cryptographic sealing checks for observation snapshots (Section 41.2)."""

from __future__ import annotations

from types import MappingProxyType

from .fingerprints import verify_snapshot_fingerprints
from .snapshot import ObservationSnapshot
from .types import SnapshotIntegrityError

__all__ = (
    "is_snapshot_immutable",
    "seal_snapshot",
)


def is_snapshot_immutable(snapshot: ObservationSnapshot) -> bool:
    """Return True if ``snapshot`` has frozen collections and immutable mapping proxies."""
    if not isinstance(snapshot, ObservationSnapshot):
        return False
    return (
        isinstance(snapshot.observable_definitions, tuple)
        and isinstance(snapshot.observations, tuple)
        and isinstance(snapshot.requirements, tuple)
        and isinstance(snapshot.transformations, tuple)
        and isinstance(snapshot.dependencies, tuple)
        and isinstance(snapshot.provider_versions, MappingProxyType)
        and isinstance(snapshot.metadata, MappingProxyType)
    )


def seal_snapshot(snapshot: ObservationSnapshot) -> ObservationSnapshot:
    """Verify deep immutability and cryptographic fingerprint integrity of ``snapshot``."""
    if not isinstance(snapshot, ObservationSnapshot):
        raise TypeError("snapshot must be an ObservationSnapshot")
    if not is_snapshot_immutable(snapshot):
        raise SnapshotIntegrityError("Snapshot containers are not deeply immutable")
    if not verify_snapshot_fingerprints(snapshot):
        raise SnapshotIntegrityError(
            f"Snapshot {snapshot.snapshot_id!r} failed fingerprint integrity verification"
        )
    return snapshot
