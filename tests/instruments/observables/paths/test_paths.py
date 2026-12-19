"""Unit tests for Section 34 — Observation paths (observables/paths/)."""

from __future__ import annotations

import importlib
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from commodex.instruments.observables.paths import (
    BarrierDirection,
    BarrierMonitoringOutcome,
    ObservationPathRegistry,
    PathCategory,
    PathPoint,
    PathSamplingDensity,
    PathSegment,
    align_multi_underlying_paths,
    assess_path_continuity,
    build_segmented_path,
    combine_partial_with_projection,
    compute_occupation_time,
    compute_path_coverage,
    compute_path_cumulative,
    compute_path_extrema,
    create_partial_realised_path,
    create_projected_path,
    create_realised_path,
    create_scenario_path,
    create_simulated_path,
    detect_threshold_crossings,
    evaluate_barrier_monitoring,
    slice_path_to_window,
    validate_barrier_result_for_settlement,
    validate_path_for_realised_settlement,
)
from commodex.instruments.observables.schedules.types import MonitoringMode
from commodex.instruments.observables.types import ObservationWindow


def _utc(year: int, month: int, day: int, hour: int = 0) -> datetime:
    return datetime(year, month, day, hour, 0, tzinfo=timezone.utc)


def test_all_eighteen_path_modules_importable() -> None:
    modules = (
        "base",
        "types",
        "realised_path",
        "projected_path",
        "scenario_path",
        "partial_path",
        "multi_underlying",
        "extrema",
        "cumulative",
        "threshold_crossing",
        "barrier_monitoring",
        "occupation_time",
        "observation_windows",
        "path_segments",
        "continuity",
        "coverage",
        "validation",
    )
    base = "commodex.instruments.observables.paths"
    pkg = importlib.import_module(base)
    assert hasattr(pkg, "ObservationPath")
    for mod in modules:
        imported = importlib.import_module(f"{base}.{mod}")
        assert imported is not None


def test_section_34_2_continuous_barrier_epistemology_four_outcomes() -> None:
    pts_below = (
        PathPoint(observation_id="P1", timestamp=_utc(2026, 6, 1, 18), value=Decimal("80"), unit="USD/bbl", currency="USD"),
        PathPoint(observation_id="P2", timestamp=_utc(2026, 6, 2, 18), value=Decimal("85"), unit="USD/bbl", currency="USD"),
        PathPoint(observation_id="P3", timestamp=_utc(2026, 6, 3, 18), value=Decimal("88"), unit="USD/bbl", currency="USD"),
    )
    # 1. Sparsely observed realised daily path NEVER establishes CONFIRMED_NOT_TRIGGERED for a CONTINUOUS barrier!
    sparse_realised = create_realised_path(
        "PATH-SPARSE",
        observable_reference="CRUDE_DEC26",
        points=pts_below,
        unit="USD/bbl",
        currency="USD",
        sampling_density=PathSamplingDensity.SPARSE_OR_DISCRETE,
        is_complete=True,
    )
    sparse_cont_res = evaluate_barrier_monitoring(
        sparse_realised,
        barrier_level=Decimal("90"),
        direction=BarrierDirection.UP,
        required_monitoring_mode=MonitoringMode.CONTINUOUS,
    )
    assert sparse_cont_res.outcome is BarrierMonitoringOutcome.NOT_TRIGGERED_AT_OBSERVED_POINTS
    assert sparse_cont_res.is_confirmed_realised is False
    assert "BARRIER_OUTCOME_NOT_CONFIRMED" in validate_barrier_result_for_settlement(sparse_cont_res).error_codes

    # 2. Same complete daily path under DISCRETE monitoring DOES confirm CONFIRMED_NOT_TRIGGERED
    discrete_res = evaluate_barrier_monitoring(
        sparse_realised,
        barrier_level=Decimal("90"),
        direction=BarrierDirection.UP,
        required_monitoring_mode=MonitoringMode.DISCRETE,
    )
    assert discrete_res.outcome is BarrierMonitoringOutcome.CONFIRMED_NOT_TRIGGERED
    assert discrete_res.is_confirmed_realised is True
    assert validate_barrier_result_for_settlement(discrete_res).is_valid

    # 3. Complete verified continuous feed with no breach -> CONFIRMED_NOT_TRIGGERED
    cont_verified = create_realised_path(
        "PATH-CONT-OK",
        observable_reference="CRUDE_DEC26",
        points=pts_below,
        unit="USD/bbl",
        currency="USD",
        sampling_density=PathSamplingDensity.CONTINUOUS_VERIFIED,
        is_complete=True,
    )
    cont_ok_res = evaluate_barrier_monitoring(
        cont_verified,
        barrier_level=Decimal("90"),
        direction=BarrierDirection.UP,
        required_monitoring_mode=MonitoringMode.CONTINUOUS,
    )
    assert cont_ok_res.outcome is BarrierMonitoringOutcome.CONFIRMED_NOT_TRIGGERED
    assert cont_ok_res.is_confirmed_realised is True

    # 4. Realised breach at any observed point -> CONFIRMED_TRIGGERED (even on sparse path!)
    pts_hit = pts_below + (
        PathPoint(observation_id="P4", timestamp=_utc(2026, 6, 4, 18), value=Decimal("91"), unit="USD/bbl", currency="USD"),
    )
    sparse_hit = create_realised_path("PATH-HIT", observable_reference="CRUDE_DEC26", points=pts_hit, unit="USD/bbl", currency="USD")
    hit_res = evaluate_barrier_monitoring(
        sparse_hit,
        barrier_level=Decimal("90"),
        direction=BarrierDirection.UP,
        required_monitoring_mode=MonitoringMode.CONTINUOUS,
    )
    assert hit_res.outcome is BarrierMonitoringOutcome.CONFIRMED_TRIGGERED
    assert hit_res.is_confirmed_realised is True
    assert hit_res.first_trigger_observation_id == "P4"

    # 5. Simulated / scenario path crossing barrier is INDETERMINATE for realised settlement (never confused with realised!)
    sim_path = create_simulated_path(
        "PATH-SIM-1",
        observable_reference="CRUDE_DEC26",
        points=pts_hit,
        unit="USD/bbl",
        currency="USD",
        simulation_run_id="MC-001",
    )
    sim_res = evaluate_barrier_monitoring(
        sim_path,
        barrier_level=Decimal("90"),
        direction=BarrierDirection.UP,
        required_monitoring_mode=MonitoringMode.CONTINUOUS,
    )
    assert sim_res.outcome is BarrierMonitoringOutcome.INDETERMINATE
    assert sim_res.is_confirmed_realised is False
    assert sim_res.hypothetical_trigger_observed is True


def test_section_34_1_and_34_2_all_path_categories_stats_alignment_segments_and_continuity() -> None:
    req_win = ObservationWindow(start=_utc(2026, 7, 1, 0), end=_utc(2026, 7, 5, 0))
    p1 = PathPoint(observation_id="P1", timestamp=_utc(2026, 7, 1, 0), value=Decimal("70"), unit="USD/bbl", currency="USD")
    p2 = PathPoint(observation_id="P2", timestamp=_utc(2026, 7, 2, 0), value=Decimal("82"), unit="USD/bbl", currency="USD")
    p3 = PathPoint(observation_id="P3", timestamp=_utc(2026, 7, 3, 0), value=Decimal("75"), unit="USD/bbl", currency="USD")
    p4 = PathPoint(observation_id="P4", timestamp=_utc(2026, 7, 4, 0), value=Decimal("85"), unit="USD/bbl", currency="USD")

    # Partial realised + forecast + scenario combination
    partial = create_partial_realised_path(
        "PART-1",
        observable_reference="CRUDE",
        points=(p1, p2),
        unit="USD/bbl",
        currency="USD",
        required_window=req_win,
        as_of=_utc(2026, 7, 2, 12),
    )
    proj = create_projected_path(
        "PROJ-1",
        observable_reference="CRUDE",
        points=(p3, p4),
        unit="USD/bbl",
        currency="USD",
        model_reference="FWD_CURVE_V1",
    )
    scen = create_scenario_path(
        "SCEN-1",
        observable_reference="CRUDE",
        points=(p3, p4),
        unit="USD/bbl",
        currency="USD",
        scenario_name="HIGH_STRESS",
    )
    combined = combine_partial_with_projection(partial, scen, path_id="COMB-1")
    assert combined.category is PathCategory.SCENARIO
    assert combined.is_realised_only is False
    assert "NON_REALISED_PATH" in validate_path_for_realised_settlement(combined).error_codes

    # Registry, extrema, threshold crossings, occupation time, continuity, coverage, slicing
    full_real = create_realised_path("REAL-1", observable_reference="CRUDE", points=(p1, p2, p3, p4), unit="USD/bbl", currency="USD", required_window=req_win)
    reg = ObservationPathRegistry()
    reg.register(full_real)
    assert reg.get("REAL-1") == full_real

    ext = compute_path_extrema(full_real)
    assert ext.minimum_value == Decimal("70")
    assert ext.maximum_value == Decimal("85")

    cross = detect_threshold_crossings(full_real, threshold=Decimal("80"), breach_side="above")
    assert cross.above_count == 2
    assert len(cross.upward_crossings) == 2
    assert len(cross.downward_crossings) == 1

    occ = compute_occupation_time(full_real, lower_bound=Decimal("74"), upper_bound=Decimal("83"))
    assert occ.occupied_point_count == 2  # 82 and 75
    assert occ.point_occupation_fraction == Decimal("0.5")
    assert occ.occupied_hours == Decimal("48")  # p2->p3 (24h) + p3->p4 (24h)

    cont_rep = assess_path_continuity(full_real, max_allowed_gap=timedelta(hours=12))
    assert cont_rep.has_gaps is True and len(cont_rep.gaps) == 3

    cov = compute_path_coverage(partial, expected_count=4)
    assert cov.count_coverage_ratio == Decimal("0.5")

    sliced = slice_path_to_window(full_real, ObservationWindow(start=_utc(2026, 7, 2, 0), end=_utc(2026, 7, 3, 0)))
    assert len(sliced.points) == 2

    # Cumulative path (additive quantities)
    q_pts = (
        PathPoint(observation_id="Q1", timestamp=_utc(2026, 7, 1, 0), value=Decimal("100"), unit="MWh", is_additive=True),
        PathPoint(observation_id="Q2", timestamp=_utc(2026, 7, 2, 0), value=Decimal("150"), unit="MWh", is_additive=True),
    )
    q_path = create_realised_path("Q-PATH", observable_reference="POWER.VOL", points=q_pts, unit="MWh")
    cum = compute_path_cumulative(q_path)
    assert cum.total == Decimal("250")
    with pytest.raises(ValueError, match="is_additive=False"):
        compute_path_cumulative(full_real)

    # Multi-underlying alignment & segmented path
    gas_pts = (
        PathPoint(observation_id="G1", timestamp=_utc(2026, 7, 1, 0), value=Decimal("3"), unit="USD/MMBtu", currency="USD"),
        PathPoint(observation_id="G2", timestamp=_utc(2026, 7, 2, 0), value=Decimal("3.2"), unit="USD/MMBtu", currency="USD"),
    )
    gas_path = create_realised_path("GAS-1", observable_reference="NG", points=gas_pts, unit="USD/MMBtu", currency="USD")
    multi = align_multi_underlying_paths("MULTI-1", {"crude": full_real, "gas": gas_path})
    assert len(multi.aligned_slices) == 2
    assert len(multi.unaligned_timestamps) == 2

    seg_path = build_segmented_path(
        "SEG-1",
        observable_reference="CRUDE",
        segments=(
            PathSegment(segment_id="S1", window=ObservationWindow(start=_utc(2026, 7, 1, 0), end=_utc(2026, 7, 3, 0)), path=partial),
            PathSegment(segment_id="S2", window=ObservationWindow(start=_utc(2026, 7, 3, 0), end=_utc(2026, 7, 5, 0)), path=proj),
        ),
    )
    assert len(seg_path.segments) == 2
