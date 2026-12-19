"""Pinned cryptographic references to sealed ObservationSnapshots (Section 41.2)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from .snapshot import ObservationSnapshot
from .types import _opt_text, _req_utc

__all__ = (
    "SnapshotReference",
    "create_snapshot_reference",
    "matches_snapshot_reference",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SnapshotReference:
    """Lightweight pinned reference tying a contract valuation or settlement to an exact snapshot."""

    snapshot_id: str
    root_fingerprint: str
    knowledge_time: datetime
    implementation_version: str
    location_uri: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "snapshot_id", _text(self.snapshot_id, "snapshot_id"))
        object.__setattr__(self, "root_fingerprint", _text(self.root_fingerprint, "root_fingerprint"))
        object.__setattr__(self, "knowledge_time", _req_utc(self.knowledge_time, "knowledge_time"))
        object.__setattr__(self, "implementation_version", _text(self.implementation_version, "implementation_version"))
        object.__setattr__(self, "location_uri", _opt_text(self.location_uri, "location_uri"))


def create_snapshot_reference(
    snapshot: ObservationSnapshot,
    *,
    location_uri: str | None = None,
) -> SnapshotReference:
    """Create a pinned :class:`SnapshotReference` from ``snapshot``."""
    if not isinstance(snapshot, ObservationSnapshot):
        raise TypeError("snapshot must be an ObservationSnapshot")
    return SnapshotReference(
        snapshot_id=snapshot.snapshot_id,
        root_fingerprint=snapshot.root_fingerprint,
        knowledge_time=snapshot.knowledge_time,
        implementation_version=snapshot.implementation_version,
        location_uri=location_uri,
    )


def matches_snapshot_reference(
    snapshot: ObservationSnapshot,
    reference: SnapshotReference,
) -> bool:
    """Return True iff ``snapshot`` matches ``reference``'s root fingerprint, knowledge time, and version."""
    if not isinstance(snapshot, ObservationSnapshot) or not isinstance(reference, SnapshotReference):
        raise TypeError("Expected ObservationSnapshot and SnapshotReference")
    return (
        snapshot.root_fingerprint == reference.root_fingerprint
        and snapshot.knowledge_time == reference.knowledge_time
        and snapshot.implementation_version == reference.implementation_version
    )
