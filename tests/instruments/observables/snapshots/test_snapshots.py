"""Unit tests for Section 41.2 — Snapshots (observables/snapshots/)."""

from __future__ import annotations

import importlib
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.observables.enums import (
    MissingObservationPolicy,
    ObservationPerspective,
    ObservationStatus,
    RevisionPolicy,
)
from commodex.instruments.observables.snapshots import (
    ObservationSnapshotBuilder,
    SnapshotAvailabilityPolicy,
    SnapshotDependencyEntry,
    SnapshotIntegrityError,
    SnapshotObservableDefinition,
    SnapshotObservationEntry,
    SnapshotRequirementEntry,
    SnapshotTransformationEntry,
    compare_snapshots,
    create_snapshot_reference,
    is_snapshot_immutable,
    matches_snapshot_reference,
    restore_snapshot,
    seal_snapshot,
    serialize_snapshot,
    snapshot_to_json,
    validate_snapshot,
    verify_snapshot_fingerprints,
)


def _utc(y: int, m: int, d: int, h: int = 12) -> datetime:
    return datetime(y, m, d, h, 0, tzinfo=timezone.utc)


def test_all_ten_snapshots_modules_importable() -> None:
    modules = (
        "__init__",
        "types",
        "snapshot",
        "builder",
        "immutable",
        "references",
        "restore",
        "comparison",
        "fingerprints",
        "validation",
    )
    for mod in modules:
        name = (
            "commodex.instruments.observables.snapshots"
            if mod == "__init__"
            else f"commodex.instruments.observables.snapshots.{mod}"
        )
        imported = importlib.import_module(name)
        assert imported is not None


def test_section_41_2_all_nine_components_determinism_restore_tamper_detection_and_diff() -> None:
    cutoff = _utc(2026, 7, 31, 20)
    policy = SnapshotAvailabilityPolicy(
        perspective=ObservationPerspective.CONTRACTUAL,
        knowledge_time_source="available_at",
        revision_policy=RevisionPolicy.FINAL_ONLY,
        missing_data_policy=MissingObservationPolicy.ERROR,
    )

    def _build(snap_id: str, *, day2_val: Decimal = Decimal("82.00"), reverse_order: bool = False):
        b = ObservationSnapshotBuilder(
            snapshot_id=snap_id,
            knowledge_time=cutoff,
            implementation_version="commodex-0.1.0",
            availability_policy=policy,
            created_at=_utc(2026, 7, 31, 21),
        )
        b.add_definition(
            SnapshotObservableDefinition(
                observable_id="BENCHMARK.CRUDE.DAILY",
                version="2026.2",
                observable_type="benchmark",
                unit="USD/bbl",
                currency="USD",
                methodology_version="METH-2026.2",
            )
        )
        b.add_definition(
            SnapshotObservableDefinition(
                observable_id="DERIVED.CRUDE.AVG.JUL26",
                version="1.0",
                observable_type="derived",
                unit="USD/bbl",
                currency="USD",
            )
        )
        obs_entries = [
            SnapshotObservationEntry(
                observation_id="obs-d1",
                observable_id="BENCHMARK.CRUDE.DAILY",
                series_key="2026-07-01",
                value=Decimal("80.00"),
                unit="USD/bbl",
                currency="USD",
                revision_number=0,
                status=ObservationStatus.FINAL,
                knowledge_time=_utc(2026, 7, 1, 18),
                provider_id="PRA_EXAMPLE",
            ),
            SnapshotObservationEntry(
                observation_id="obs-d2",
                observable_id="BENCHMARK.CRUDE.DAILY",
                series_key="2026-07-02",
                value=day2_val,
                unit="USD/bbl",
                currency="USD",
                revision_number=1 if day2_val != Decimal("82.00") else 0,
                status=ObservationStatus.CORRECTED if day2_val != Decimal("82.00") else ObservationStatus.FINAL,
                knowledge_time=_utc(2026, 7, 2, 18),
                provider_id="PRA_EXAMPLE",
            ),
            SnapshotObservationEntry(
                observation_id="obs-avg",
                observable_id="DERIVED.CRUDE.AVG.JUL26",
                series_key="2026-07",
                value=(Decimal("80.00") + day2_val) / Decimal("2"),
                unit="USD/bbl",
                currency="USD",
                revision_number=0,
                status=ObservationStatus.FINAL,
                knowledge_time=_utc(2026, 7, 31, 19),
                provider_id="commodex.internal",
            ),
        ]
        if reverse_order:
            obs_entries.reverse()
        for e in obs_entries:
            b.add_observation(e)

        b.add_requirement(
            SnapshotRequirementEntry(
                requirement_id="req-avg",
                observable_id="DERIVED.CRUDE.AVG.JUL26",
                observation_key="2026-07",
                resolved_observation_id="obs-avg",
            )
        )
        b.add_provider_version("PRA_EXAMPLE", "v2026.2")
        b.add_transformation(
            SnapshotTransformationEntry(
                transformation_id="tx-mean",
                operation_name="arithmetic_mean",
                version="1.0",
                parameters={"rounding": "HALF_UP"},
            )
        )
        b.add_dependency(
            SnapshotDependencyEntry(
                dependent_observation_id="obs-avg",
                dependency_observation_id="obs-d1",
            )
        )
        b.add_dependency(
            SnapshotDependencyEntry(
                dependent_observation_id="obs-avg",
                dependency_observation_id="obs-d2",
            )
        )
        return b.build()

    snap1 = _build("snap-jul26-a", reverse_order=False)
    snap2 = _build("snap-jul26-b", reverse_order=True)

    # Order-independent deterministic root fingerprint!
    assert snap1.root_fingerprint == snap2.root_fingerprint
    assert is_snapshot_immutable(snap1) is True
    assert seal_snapshot(snap1) is snap1
    assert verify_snapshot_fingerprints(snap1) is True
    assert validate_snapshot(snap1).is_valid

    # Pinned snapshot reference matching
    ref = create_snapshot_reference(snap1, location_uri="s3://snapshots/snap-jul26-a.json")
    assert matches_snapshot_reference(snap2, ref) is True

    # JSON round-trip restoration preserves exact fingerprint and values
    raw_json = snapshot_to_json(snap1)
    restored = restore_snapshot(raw_json, verify_fingerprint=True)
    assert restored.root_fingerprint == snap1.root_fingerprint
    assert restored.get_observation("obs-avg") == snap1.get_observation("obs-avg")

    # Tampering with serialized payload is rejected by restore_snapshot!
    tampered = serialize_snapshot(snap1)
    tampered["observations"][0]["value"] = "999.99"
    with pytest.raises(SnapshotIntegrityError, match="failed SHA-256 fingerprint verification"):
        restore_snapshot(tampered, verify_fingerprint=True)

    # Comparing two snapshots detects changed components and exact observation deltas
    snap_revised = _build("snap-jul26-rev", day2_val=Decimal("82.50"))
    diff = compare_snapshots(snap1, snap_revised)
    assert diff.has_changes is True
    assert diff.changed_components == ("observations",)
    deltas = {d.series_key: d.value_delta for d in diff.changed_observations}
    assert deltas["2026-07-02"] == Decimal("0.50")
    assert deltas["2026-07"] == Decimal("0.25")
