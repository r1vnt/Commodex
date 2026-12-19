"""Component-by-component comparison between two ObservationSnapshots (Section 41.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .snapshot import ObservationSnapshot

__all__ = (
    "SnapshotObservationDiff",
    "ObservationSnapshotComparison",
    "compare_snapshots",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SnapshotObservationDiff:
    """Difference for a single ``(observable_id, series_key)`` across two snapshots."""

    observable_id: str
    series_key: str
    earlier_observation_id: str
    later_observation_id: str
    earlier_value: Decimal | None
    later_value: Decimal | None
    value_delta: Decimal | None
    revision_changed: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationSnapshotComparison:
    """Structured diff across all nine Section 41.2 snapshot components."""

    earlier_snapshot_id: str
    later_snapshot_id: str
    fingerprints_identical: bool
    changed_components: tuple[str, ...]
    added_observation_keys: tuple[tuple[str, str], ...]
    removed_observation_keys: tuple[tuple[str, str], ...]
    changed_observations: tuple[SnapshotObservationDiff, ...]
    provider_version_changes: tuple[str, ...]

    @property
    def has_changes(self) -> bool:
        return not self.fingerprints_identical


def compare_snapshots(
    earlier: ObservationSnapshot,
    later: ObservationSnapshot,
) -> ObservationSnapshotComparison:
    """Compare ``earlier`` and ``later`` across every snapshot component and fingerprint."""
    if not isinstance(earlier, ObservationSnapshot) or not isinstance(later, ObservationSnapshot):
        raise TypeError("earlier and later must be ObservationSnapshot instances")
    assert earlier.fingerprints is not None and later.fingerprints is not None

    ef = earlier.fingerprints
    lf = later.fingerprints
    changed_components: list[str] = []
    for name, attr in (
        ("observable_definitions", "definitions_fingerprint"),
        ("observations", "observations_fingerprint"),
        ("requirements", "requirements_fingerprint"),
        ("policy_or_knowledge_time", "policy_fingerprint"),
        ("provider_versions", "providers_fingerprint"),
        ("transformations", "transformations_fingerprint"),
        ("dependencies", "dependencies_fingerprint"),
    ):
        if getattr(ef, attr) != getattr(lf, attr):
            changed_components.append(name)

    e_obs = {(o.observable_id, o.series_key): o for o in earlier.observations}
    l_obs = {(o.observable_id, o.series_key): o for o in later.observations}

    added = tuple(sorted(set(l_obs) - set(e_obs)))
    removed = tuple(sorted(set(e_obs) - set(l_obs)))
    obs_diffs: list[SnapshotObservationDiff] = []

    for key in sorted(set(e_obs) & set(l_obs)):
        eo = e_obs[key]
        lo = l_obs[key]
        if eo != lo:
            delta = (
                lo.value - eo.value
                if (eo.value is not None and lo.value is not None and eo.unit == lo.unit and eo.currency == lo.currency)
                else None
            )
            obs_diffs.append(
                SnapshotObservationDiff(
                    observable_id=key[0],
                    series_key=key[1],
                    earlier_observation_id=eo.observation_id,
                    later_observation_id=lo.observation_id,
                    earlier_value=eo.value,
                    later_value=lo.value,
                    value_delta=delta,
                    revision_changed=eo.revision_number != lo.revision_number,
                )
            )

    all_provs = sorted(set(earlier.provider_versions) | set(later.provider_versions))
    prov_changes = tuple(
        p for p in all_provs if earlier.provider_versions.get(p) != later.provider_versions.get(p)
    )

    return ObservationSnapshotComparison(
        earlier_snapshot_id=earlier.snapshot_id,
        later_snapshot_id=later.snapshot_id,
        fingerprints_identical=ef.root_fingerprint == lf.root_fingerprint,
        changed_components=tuple(changed_components),
        added_observation_keys=added,
        removed_observation_keys=removed,
        changed_observations=tuple(obs_diffs),
        provider_version_changes=prov_changes,
    )
