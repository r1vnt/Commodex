"""Integrity, point-in-time cutoff, and referential validation for ObservationSnapshots (Section 41.2)."""

from __future__ import annotations

from dataclasses import dataclass

from .fingerprints import verify_snapshot_fingerprints
from .snapshot import ObservationSnapshot

__all__ = (
    "SnapshotValidationIssue",
    "SnapshotValidationReport",
    "validate_snapshot",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SnapshotValidationIssue:
    """Single validation issue found in an :class:`ObservationSnapshot`."""

    code: str
    message: str
    severity: str = "error"
    subject_id: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class SnapshotValidationReport:
    """Structured validation outcome for an :class:`ObservationSnapshot`."""

    is_valid: bool
    issues: tuple[SnapshotValidationIssue, ...]

    @property
    def errors(self) -> tuple[SnapshotValidationIssue, ...]:
        return tuple(i for i in self.issues if i.severity == "error")


def validate_snapshot(snapshot: ObservationSnapshot) -> SnapshotValidationReport:
    """Validate cryptographic fingerprint integrity, PIT cutoff safety, and referential completeness."""
    if not isinstance(snapshot, ObservationSnapshot):
        raise TypeError("snapshot must be an ObservationSnapshot")

    issues: list[SnapshotValidationIssue] = []

    # 1. Fingerprint integrity
    if not verify_snapshot_fingerprints(snapshot):
        issues.append(
            SnapshotValidationIssue(
                code="FINGERPRINT_MISMATCH",
                message="Snapshot cryptographic fingerprints do not match its contents",
                subject_id=snapshot.snapshot_id,
            )
        )

    def_ids = {d.observable_id for d in snapshot.observable_definitions}
    obs_ids = {o.observation_id for o in snapshot.observations}

    # 2. Point-in-time safety & definition coverage for every observation
    for o in snapshot.observations:
        if o.knowledge_time > snapshot.knowledge_time:
            issues.append(
                SnapshotValidationIssue(
                    code="OBSERVATION_EXCEEDS_KNOWLEDGE_TIME",
                    message=(
                        f"Observation {o.observation_id!r} has knowledge_time {o.knowledge_time.isoformat()} "
                        f"> snapshot.knowledge_time {snapshot.knowledge_time.isoformat()}"
                    ),
                    subject_id=o.observation_id,
                )
            )
        if def_ids and o.observable_id not in def_ids:
            issues.append(
                SnapshotValidationIssue(
                    code="MISSING_OBSERVABLE_DEFINITION",
                    message=f"Observation {o.observation_id!r} references undefined observable {o.observable_id!r}",
                    subject_id=o.observation_id,
                )
            )

    # 3. Requirement bindings reference existing snapshot observations
    for req in snapshot.requirements:
        if req.resolved_observation_id is not None and req.resolved_observation_id not in obs_ids:
            issues.append(
                SnapshotValidationIssue(
                    code="UNRESOLVED_REQUIREMENT_TARGET",
                    message=(
                        f"Requirement {req.requirement_id!r} references observation "
                        f"{req.resolved_observation_id!r} absent from snapshot"
                    ),
                    subject_id=req.requirement_id,
                )
            )

    # 4. Dependency graph endpoints exist inside snapshot
    for dep in snapshot.dependencies:
        if dep.dependent_observation_id not in obs_ids or dep.dependency_observation_id not in obs_ids:
            issues.append(
                SnapshotValidationIssue(
                    code="DANGLING_DEPENDENCY_REFERENCE",
                    message=(
                        f"Dependency {dep.dependent_observation_id!r} -> {dep.dependency_observation_id!r} "
                        "references an observation absent from snapshot"
                    ),
                    subject_id=dep.dependent_observation_id,
                )
            )

    return SnapshotValidationReport(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
