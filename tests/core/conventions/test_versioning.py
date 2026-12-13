"""Unit tests for commodex.core.conventions.versioning (Sections 6.1–6.8)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from dataclasses import replace

import pytest

from commodex.core.conventions.enums import ConventionFamily, ConventionStatus
from commodex.core.conventions.exceptions import (
    CircularConventionReferenceError,
    ConventionSupersessionError,
    DuplicateConventionError,
    HistoricalConventionUnavailableError,
    IncompatibleConventionVersionError,
    InvalidConventionVersionError,
    OverlappingEffectivePeriodError,
)
from commodex.core.conventions.types import ConventionSpec, EffectivePeriod
from commodex.core.conventions.versioning import (
    UnknownPublicationPolicy,
    VersionCategory,
    VersionManifest,
    VersionStore,
    compare_snapshots,
    compare_versions,
    create_snapshot,
    deprecate_version,
    detect_version_conflicts,
    diff_versions,
    fingerprint_version,
    get_change_log,
    get_effective_version,
    get_latest_version,
    get_version,
    get_version_as_of,
    get_version_history,
    list_versions,
    migrate_version,
    parse_version,
    pin_version,
    register_alias,
    register_version,
    resolve_historical_alias,
    restore_snapshot,
    rollback_version,
    supersede_version,
    unpin_version,
    validate_compatibility,
    validate_effective_periods,
    validate_version,
    withdraw_version,
)


def _spec(cid: str, version: str, params: dict[str, object], start: date | None = None, end: date | None = None) -> ConventionSpec:
    return ConventionSpec(
        convention_id=cid,
        family=ConventionFamily.DAY_COUNT,
        version=version,
        parameters=params,
        effective_period=EffectivePeriod(start=start, end=end),
    )


def test_version_categories_semver_and_external_identifiers() -> None:
    manifest = VersionManifest(
        convention_version="1.2.3",
        provider_version="ICE-RULEBOOK-2026-Q1",
        registry_version="2026.04",
        calendar_version="2026.1",
        units_version="1.0.0",
    )
    cats = manifest.as_category_map()
    assert set(cats.keys()) == set(VersionCategory)
    assert cats[VersionCategory.PROVIDER] == "ICE-RULEBOOK-2026-Q1"

    # SemVer 2.0.0 parsing & precedence
    p = parse_version("2.1.0-rc.1+build.42", strict_semver=True)
    assert p.is_semver is True
    assert (p.major, p.minor, p.patch, p.prerelease, p.build_metadata) == (2, 1, 0, ("rc", "1"), "build.42")
    assert compare_versions("1.0.0-alpha", "1.0.0") == -1
    assert compare_versions("1.0.0-alpha.2", "1.0.0-alpha.10") == -1
    assert compare_versions("1.2.0+a", "1.2.0+b") == 0
    assert compare_versions("2.0.0", "1.9.9") == 1

    # Arbitrary external identifiers accepted unless strict_semver=True
    ext = validate_version("PL-DOC-2026-REV4")
    assert ext.is_semver is False and ext.scheme == "external"
    assert parse_version("2026-04-01").scheme == "date"
    assert compare_versions("2026-03-01", "2026-04-01") == -1
    assert compare_versions("r9", "r10") == -1
    with pytest.raises(InvalidConventionVersionError):
        validate_version("PL-DOC-2026-REV4", strict_semver=True)

    # Compatibility checks
    assert validate_compatibility("1.0.0", "1.3.0") is True
    with pytest.raises(IncompatibleConventionVersionError):
        validate_compatibility("1.0.0", "2.0.0")
    with pytest.raises(IncompatibleConventionVersionError):
        validate_compatibility("1.0.0", "1.1.0", allow_minor_upgrade=False)
    assert validate_compatibility("DOC-A", "DOC-A") is True
    with pytest.raises(IncompatibleConventionVersionError):
        validate_compatibility("DOC-A", "DOC-B")


def test_bitemporal_no_lookahead_supersession_gaps_and_lifecycle() -> None:
    store = VersionStore()
    cid = "CUSTOM.GAS.DC"

    # V1 announced Jan 10, effective from Jan 1 onward
    v1_spec = _spec(cid, "1.0.0", {"denominator": 360}, start=date(2026, 1, 1))
    r1 = register_version(
        store,
        v1_spec,
        published_at=datetime(2026, 1, 10, 9, 0, tzinfo=UTC),
        retrieved_at=datetime(2026, 1, 10, 9, 5, tzinfo=UTC),
        recorded_at=datetime(2026, 1, 10, 9, 10, tzinfo=UTC),
    )
    assert r1.meta.published_at != r1.meta.retrieved_at != r1.meta.recorded_at

    # Duplicate version rejected (immutable historical versions)
    with pytest.raises(DuplicateConventionError):
        register_version(store, v1_spec)

    # V2 announced March 15, effective April 1, supersedes V1
    v2_spec = _spec(cid, "2.0.0", {"denominator": 365}, start=date(2026, 4, 1))
    r2 = supersede_version(
        store,
        "1.0.0",
        v2_spec,
        published_at=datetime(2026, 3, 15, 12, 0, tzinfo=UTC),
        recorded_at=datetime(2026, 3, 15, 12, 30, tzinfo=UTC),
        change_reason="Annual rulebook update effective April 1",
    )
    assert r2.meta.supersedes == "1.0.0"

    # Superseded V1 remains accessible historically; NO look-ahead bias before March 15!
    as_of_feb = get_version_as_of(
        store, cid, effective_date=date(2026, 4, 15), as_of=datetime(2026, 2, 1, tzinfo=UTC)
    )
    assert as_of_feb.meta.version == "1.0.0"
    assert as_of_feb.spec.parameters["denominator"] == 360

    # After March 15 knowledge cutoff, April 15 resolves to V2
    as_of_mar20 = get_version_as_of(
        store, cid, effective_date=date(2026, 4, 15), as_of=datetime(2026, 3, 20, tzinfo=UTC)
    )
    assert as_of_mar20.meta.version == "2.0.0"
    assert as_of_mar20.spec.parameters["denominator"] == 365

    # Unknown publication time handling
    cid_unpub = "CUSTOM.UNPUB"
    register_version(store, _spec(cid_unpub, "1.0.0", {"denominator": 360}), published_at=None)
    with pytest.raises(HistoricalConventionUnavailableError):
        get_version_as_of(store, cid_unpub, date(2026, 5, 1), datetime(2026, 5, 1, tzinfo=UTC))
    with pytest.raises(HistoricalConventionUnavailableError):
        get_version_as_of(
            store,
            cid_unpub,
            date(2026, 5, 1),
            datetime(2026, 5, 1, tzinfo=UTC),
            unknown_publication=UnknownPublicationPolicy.EXCLUDE,
        )
    inc = get_version_as_of(
        store,
        cid_unpub,
        date(2026, 5, 1),
        datetime(2026, 5, 1, tzinfo=UTC),
        unknown_publication=UnknownPublicationPolicy.INCLUDE_UNPUBLISHED,
    )
    assert inc.meta.version == "1.0.0"

    # Effective-period gaps allowed, overlaps rejected
    cid_gap = "CUSTOM.GAP"
    register_version(store, _spec(cid_gap, "1.0.0", {"denominator": 360}, start=date(2026, 1, 1), end=date(2026, 3, 1)))
    register_version(store, _spec(cid_gap, "2.0.0", {"denominator": 365}, start=date(2026, 4, 1), end=date(2026, 6, 1)))
    assert len(validate_effective_periods(store, convention_id=cid_gap)) == 2
    with pytest.raises(HistoricalConventionUnavailableError):
        get_effective_version(store, cid_gap, date(2026, 3, 15))
    with pytest.raises(OverlappingEffectivePeriodError):
        register_version(store, _spec(cid_gap, "3.0.0", {"denominator": 366}, start=date(2026, 5, 1), end=date(2026, 7, 1)))

    # Deprecate, withdraw, draft exclusion, and rollback without destroying history
    register_version(store, _spec(cid, "3.0.0-draft", {"denominator": 364}), status=ConventionStatus.DRAFT)
    assert all(r.meta.version != "3.0.0-draft" for r in list_versions(store, cid))
    assert any(r.meta.version == "3.0.0-draft" for r in list_versions(store, cid, include_draft=True))

    deprecate_version(store, cid, "2.0.0", reason="Superseded by rollback")
    rolled = rollback_version(store, cid, target_version="1.0.0", new_version="2.0.1", reason="Revert regression")
    assert rolled.spec.parameters["denominator"] == 360
    assert len(get_version_history(store, cid)) == 4
    assert any(ev.event_type == "rollback_version" for ev in get_change_log(store, convention_id=cid))

    withdraw_version(store, cid, "3.0.0-draft", reason="Abandoned draft")
    assert get_version(store, cid, "3.0.0-draft").meta.status is ConventionStatus.WITHDRAWN

    # Diff & migrate
    diff = diff_versions(store, cid, "1.0.0", "2.0.0")
    assert diff.changed_parameters["denominator"] == (360, 365)
    assert diff.content_hash_changed is True
    migrated = migrate_version(r2, target_schema_version="1.0.0")
    assert migrated.meta.content_hash == fingerprint_version(r2)
    assert detect_version_conflicts(store, convention_id=cid) == ()


def test_pinning_aliases_snapshots_invalidation_and_thread_safety() -> None:
    store = VersionStore(
        registry_version="2026.1",
        providers={"desk_feed": "v2026.03"},
        calendar_references={"ICE_ENERGY": "2026.1"},
        units_references={"commodex.units": "1.0.0"},
        resolution_policies={"default": "strict"},
        calculation_implementations=("day_count.actual_fixed",),
    )
    invalidations: list[int] = []
    store.add_invalidation_hook(lambda: invalidations.append(1))

    cid = "CUSTOM.SETTLE.A"
    register_version(store, _spec(cid, "1.0.0", {"denominator": 360}, start=date(2026, 1, 1), end=date(2026, 7, 1)))
    register_version(store, _spec(cid, "2.0.0", {"denominator": 365}, start=date(2026, 7, 1)))
    assert len(invalidations) == 2

    # Pinning & unpinning
    assert get_latest_version(store, cid).meta.version == "2.0.0"
    pin_version(store, cid, "1.0.0")
    assert get_latest_version(store, cid).meta.version == "1.0.0"
    assert unpin_version(store, cid) == "1.0.0"
    assert get_latest_version(store, cid).meta.version == "2.0.0"

    # Historical alias resolution + cycle protection
    register_alias(store, "LEGACY.SETTLE", cid, effective_from=date(2026, 1, 1))
    assert resolve_historical_alias(store, "LEGACY.SETTLE", effective_date=date(2026, 5, 1)) == cid
    assert get_version(store, "LEGACY.SETTLE", "1.0.0").meta.convention_id == cid
    with pytest.raises(CircularConventionReferenceError):
        register_alias(store, cid, "LEGACY.SETTLE", effective_from=date(2026, 1, 1))

    # Supersession error on missing target
    with pytest.raises(ConventionSupersessionError):
        supersede_version(store, "9.9.9", _spec(cid, "3.0.0", {"denominator": 366}))

    # Deterministic snapshot creation, restore, and compare
    snap1 = create_snapshot(store, snapshot_id="SNAP-1", snapshot_version="1.0.0")
    snap1_repeat = create_snapshot(store, snapshot_id="SNAP-1-COPY", snapshot_version="1.0.0")
    assert snap1.fingerprint == snap1_repeat.fingerprint
    assert snap1.calendar_references["ICE_ENERGY"] == "2026.1"
    assert snap1.units_references["commodex.units"] == "1.0.0"
    assert snap1.providers["desk_feed"] == "v2026.03"
    assert "day_count.actual_fixed" in snap1.calculation_implementations

    # Mutate store, create snap2, compare, then restore snap1
    pin_version(store, cid, "1.0.0")
    snap2 = create_snapshot(store, snapshot_id="SNAP-2", snapshot_version="1.0.1")
    sdiff = compare_snapshots(snap1, snap2)
    assert sdiff.fingerprint_changed is True
    assert sdiff.changed_pins[cid] == (None, "1.0.0")

    restored = restore_snapshot(snap1)
    assert get_latest_version(restored, cid).meta.version == "2.0.0"
    assert create_snapshot(restored, snapshot_id="SNAP-R", snapshot_version="1.0.0").fingerprint == snap1.fingerprint

    # Thread-safe concurrent version registrations
    def _worker(i: int) -> str:
        s = _spec(f"THREAD.CONV.{i}", "1.0.0", {"denominator": 360 + (i % 6)})
        return register_version(store, s).meta.convention_id

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_worker, range(24)))
    assert len(results) == 24
    assert len(set(results)) == 24
