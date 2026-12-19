"""Unit tests for Section 41.1 — History (observables/history/)."""

from __future__ import annotations

import importlib
from datetime import date, datetime, timezone
from decimal import Decimal

from commodex.instruments.observables.enums import ObservationStatus, RevisionPolicy
from commodex.instruments.observables.history import (
    HistoricalObservation,
    HistoricalQuerySpec,
    build_vintage_snapshot,
    compare_historical_series,
    execute_historical_query,
    filter_historical_observations,
    get_available_vintages,
    get_first_available_series,
    get_observation_history,
    get_revision_history,
    get_series_as_of,
    get_series_by_version,
    get_series_history,
    list_available_versions,
    reconcile_historical_series,
    validate_historical_series,
)


def _utc(y: int, m: int, d: int, h: int = 12) -> datetime:
    return datetime(y, m, d, h, 0, tzinfo=timezone.utc)


def test_all_twelve_history_modules_importable() -> None:
    modules = (
        "__init__",
        "types",
        "series",
        "versions",
        "revisions",
        "point_in_time",
        "historical_query",
        "vintage",
        "comparison",
        "filtering",
        "reconciliation",
        "validation",
        "temporal",
    )
    for mod in modules:
        name = (
            "commodex.instruments.observables.history"
            if mod == "__init__"
            else f"commodex.instruments.observables.history.{mod}"
        )
        imported = importlib.import_module(name)
        assert imported is not None
    assert callable(get_observation_history)


def test_section_41_1_all_required_history_functions_vintages_and_reconciliation() -> None:
    o1_v0 = HistoricalObservation(
        observation_id="crude-0701-v0",
        observable_reference="BENCHMARK.CRUDE.DAILY",
        series_key="2026-07-01",
        reference_date=date(2026, 7, 1),
        value=Decimal("80.00"),
        unit="USD/bbl",
        currency="USD",
        observed_at=_utc(2026, 7, 1, 16),
        published_at=_utc(2026, 7, 1, 18),
        available_at=_utc(2026, 7, 1, 18),
        revision_number=0,
        version="2026.1",
        status=ObservationStatus.PRELIMINARY,
        source_reference="FEED_A",
    )
    o1_v1 = HistoricalObservation(
        observation_id="crude-0701-v1",
        observable_reference="BENCHMARK.CRUDE.DAILY",
        series_key="2026-07-01",
        reference_date=date(2026, 7, 1),
        value=Decimal("80.40"),
        unit="USD/bbl",
        currency="USD",
        observed_at=_utc(2026, 7, 1, 16),
        published_at=_utc(2026, 7, 3, 9),
        available_at=_utc(2026, 7, 3, 9),
        revision_number=1,
        version="2026.2",
        status=ObservationStatus.FINAL,
        supersedes_observation_id="crude-0701-v0",
        source_reference="FEED_A",
    )
    o2_v0 = HistoricalObservation(
        observation_id="crude-0702-v0",
        observable_reference="BENCHMARK.CRUDE.DAILY",
        series_key="2026-07-02",
        reference_date=date(2026, 7, 2),
        value=Decimal("81.00"),
        unit="USD/bbl",
        currency="USD",
        observed_at=_utc(2026, 7, 2, 16),
        published_at=_utc(2026, 7, 2, 18),
        available_at=_utc(2026, 7, 2, 18),
        revision_number=0,
        version="2026.1",
        status=ObservationStatus.FINAL,
        source_reference="FEED_A",
    )
    all_obs = (o1_v0, o1_v1, o2_v0)

    # 1. get_series_history
    view = get_series_history(
        all_obs,
        observable_reference="BENCHMARK.CRUDE.DAILY",
        start_date=date(2026, 7, 1),
        end_date=date(2026, 7, 2),
    )
    assert view.series_keys == ("2026-07-01", "2026-07-02")
    assert len(view.observations) == 3

    # 2. get_available_vintages
    vintages = get_available_vintages(all_obs, observable_reference="BENCHMARK.CRUDE.DAILY")
    assert vintages == (_utc(2026, 7, 1, 18), _utc(2026, 7, 2, 18), _utc(2026, 7, 3, 9))

    # 3. get_series_as_of (point-in-time without look-ahead bias)
    as_of_july2 = get_series_as_of(all_obs, as_of=_utc(2026, 7, 2, 20))
    assert [o.observation_id for o in as_of_july2] == ["crude-0701-v0", "crude-0702-v0"]

    as_of_july3 = get_series_as_of(all_obs, as_of=_utc(2026, 7, 3, 12))
    assert [o.observation_id for o in as_of_july3] == ["crude-0701-v1", "crude-0702-v0"]

    final_only_july2 = get_series_as_of(
        all_obs,
        as_of=_utc(2026, 7, 2, 20),
        revision_policy=RevisionPolicy.FINAL_ONLY,
    )
    assert [o.observation_id for o in final_only_july2] == ["crude-0702-v0"]

    # 4. get_first_available_series
    first_rel = get_first_available_series(all_obs)
    assert [o.observation_id for o in first_rel] == ["crude-0701-v0", "crude-0702-v0"]

    # 5. get_revision_history
    rev_hist = get_revision_history(all_obs, series_key="2026-07-01")
    assert [o.observation_id for o in rev_hist] == ["crude-0701-v0", "crude-0701-v1"]

    # 6. compare_historical_series (vintage July 2 vs vintage July 3)
    comp = compare_historical_series(as_of_july2, as_of_july3, earlier_label="jul2", later_label="jul3")
    assert comp.has_differences is True
    assert comp.unchanged_count == 1
    assert len(comp.changed_points) == 1
    assert comp.changed_points[0].value_delta == Decimal("0.40")
    assert comp.changed_points[0].revision_changed is True

    # 7. Versions, vintage snapshots, historical query, filtering, reconciliation & validation
    assert list_available_versions(all_obs) == ("2026.1", "2026.2")
    assert len(get_series_by_version(all_obs, version="2026.2")) == 1
    v_snap = build_vintage_snapshot(all_obs, observable_reference="BENCHMARK.CRUDE.DAILY", vintage_as_of=_utc(2026, 7, 3, 12))
    assert len(v_snap.observations) == 2

    q_res = execute_historical_query(
        all_obs,
        HistoricalQuerySpec(
            observable_reference="BENCHMARK.CRUDE.DAILY",
            as_of=_utc(2026, 7, 3, 12),
            start_date=date(2026, 7, 1),
            end_date=date(2026, 7, 1),
        ),
    )
    assert [o.observation_id for o in q_res] == ["crude-0701-v1"]
    assert len(filter_historical_observations(all_obs, source_reference="FEED_A", statuses=(ObservationStatus.FINAL,))) == 2

    recon = reconcile_historical_series(as_of_july2, as_of_july3, tolerance=Decimal("0.10"))
    assert not recon.is_reconciled
    assert recon.mismatched_keys == ("2026-07-01",)
    assert recon.max_abs_delta == Decimal("0.40")

    assert validate_historical_series(all_obs, as_of=_utc(2026, 7, 4, 0)).is_valid
    assert not validate_historical_series(all_obs, as_of=_utc(2026, 7, 2, 20)).is_valid
