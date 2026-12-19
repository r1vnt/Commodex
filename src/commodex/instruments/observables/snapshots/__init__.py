"""Deterministic, cryptographically fingerprinted observation snapshots (Section 41.2)."""

from __future__ import annotations

from .builder import ObservationSnapshotBuilder
from .comparison import (
    ObservationSnapshotComparison,
    SnapshotObservationDiff,
    compare_snapshots,
)
from .fingerprints import compute_snapshot_fingerprints, verify_snapshot_fingerprints
from .immutable import is_snapshot_immutable, seal_snapshot
from .references import (
    SnapshotReference,
    create_snapshot_reference,
    matches_snapshot_reference,
)
from .restore import restore_snapshot, serialize_snapshot, snapshot_to_json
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
from .validation import (
    SnapshotValidationIssue,
    SnapshotValidationReport,
    validate_snapshot,
)

__all__ = (
    # Core component types (all 9 Section 41.2 components)
    "SnapshotIntegrityError",
    "SnapshotObservableDefinition",
    "SnapshotObservationEntry",
    "SnapshotRequirementEntry",
    "SnapshotAvailabilityPolicy",
    "SnapshotTransformationEntry",
    "SnapshotDependencyEntry",
    "SnapshotFingerprints",
    # Snapshot container, builder & immutability
    "ObservationSnapshot",
    "ObservationSnapshotBuilder",
    "is_snapshot_immutable",
    "seal_snapshot",
    # Fingerprints, references, restore, comparison & validation
    "compute_snapshot_fingerprints",
    "verify_snapshot_fingerprints",
    "SnapshotReference",
    "create_snapshot_reference",
    "matches_snapshot_reference",
    "serialize_snapshot",
    "snapshot_to_json",
    "restore_snapshot",
    "SnapshotObservationDiff",
    "ObservationSnapshotComparison",
    "compare_snapshots",
    "SnapshotValidationIssue",
    "SnapshotValidationReport",
    "validate_snapshot",
)
