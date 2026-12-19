"""Unit tests for Section 31 — Observable-aware aggregation (observables/aggregation/)."""

from __future__ import annotations

import importlib
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.observables.aggregation import (
    AggregationInput,
    AggregationMethodKind,
    GeometricDomainPolicy,
    MedianRule,
    MissingObservationHandling,
    aggregate_arithmetic_mean,
    aggregate_by_group,
    aggregate_cumulative_sum,
    aggregate_delivery_hour_weighted_mean,
    aggregate_geometric_mean,
    aggregate_maximum,
    aggregate_median,
    aggregate_minimum,
    aggregate_partial_period,
    aggregate_quantity_weighted_mean,
    aggregate_rolling,
    aggregate_sum,
    aggregate_time_weighted_mean,
    aggregate_volume_weighted_mean,
    aggregate_weighted_mean,
    compose_aggregation_results,
    validate_aggregation_result,
)
from commodex.instruments.observables.enums import ObservationStatus


def _utc(year: int, month: int, day: int, hour: int = 0) -> datetime:
    return datetime(year, month, day, hour, 0, tzinfo=timezone.utc)


def test_all_twenty_aggregation_modules_importable() -> None:
    modules = (
        "base",
        "types",
        "arithmetic",
        "geometric",
        "weighted",
        "volume_weighted",
        "time_weighted",
        "quantity_weighted",
        "delivery_weighted",
        "sum",
        "extrema",
        "median",
        "cumulative",
        "rolling",
        "partial",
        "grouped",
        "composite",
        "coverage",
        "validation",
    )
    base = "commodex.instruments.observables.aggregation"
    pkg = importlib.import_module(base)
    assert hasattr(pkg, "AggregationResult")
    for mod in modules:
        imported = importlib.import_module(f"{base}.{mod}")
        assert imported is not None


def test_all_section_31_1_core_convention_wrappers_and_result_metadata() -> None:
    obs = (
        AggregationInput(
            observation_id="O1",
            value=Decimal("40"),
            unit="USD/MWh",
            currency="USD",
            weight=Decimal("1"),
            volume=Decimal("100"),
            quantity=Decimal("10"),
            duration_hours=Decimal("1"),
            delivery_hours=Decimal("8"),
            revision=1,
            is_additive=False,
            group_key="PEAK",
        ),
        AggregationInput(
            observation_id="O2",
            value=Decimal("90"),
            unit="USD/MWh",
            currency="USD",
            weight=Decimal("3"),
            volume=Decimal("300"),
            quantity=Decimal("30"),
            duration_hours=Decimal("3"),
            delivery_hours=Decimal("24"),
            revision=2,
            is_additive=False,
            group_key="PEAK",
        ),
    )

    # Arithmetic mean: (40 + 90) / 2 = 65
    arith = aggregate_arithmetic_mean(obs)
    assert arith.value == Decimal("65")
    assert arith.unit == "USD/MWh"
    assert arith.currency == "USD"
    assert arith.included_observations == ("O1", "O2")
    assert arith.provenance.observation_versions == {"O1": 1, "O2": 2}
    assert arith.is_final is True

    # Geometric mean: sqrt(40 * 90) = sqrt(3600) = 60
    geom = aggregate_geometric_mean(obs, domain_policy=GeometricDomainPolicy.STRICTLY_POSITIVE)
    assert abs(geom.value - Decimal("60")) < Decimal("1e-12")

    # Negative price rejected by geometric mean
    neg_obs = (
        AggregationInput(observation_id="N1", value=Decimal("-10"), unit="EUR/MWh", currency="EUR"),
        AggregationInput(observation_id="N2", value=Decimal("20"), unit="EUR/MWh", currency="EUR"),
    )
    with pytest.raises(ValueError):
        aggregate_geometric_mean(neg_obs)

    # Weighted, VWAP, TWAP, Quantity-weighted, Delivery-hour-weighted: all weights 1:3 -> (40*1 + 90*3)/4 = 77.5
    assert aggregate_weighted_mean(obs).value == Decimal("77.5")
    assert aggregate_volume_weighted_mean(obs).value == Decimal("77.5")
    assert aggregate_time_weighted_mean(obs).value == Decimal("77.5")
    assert aggregate_quantity_weighted_mean(obs).value == Decimal("77.5")
    assert aggregate_delivery_hour_weighted_mean(obs).value == Decimal("77.5")

    # Extrema & Median
    assert aggregate_minimum(obs).value == Decimal("40")
    assert aggregate_maximum(obs).value == Decimal("90")
    assert aggregate_median(obs, rule=MedianRule.MIDPOINT).value == Decimal("65")
    assert aggregate_median(obs, rule=MedianRule.LOWER).value == Decimal("40")
    assert aggregate_median(obs, rule=MedianRule.UPPER).value == Decimal("90")

    # Sum rejects non-additive prices, accepts additive quantities
    with pytest.raises(ValueError, match="non-additive"):
        aggregate_sum(obs)

    vols = (
        AggregationInput(observation_id="V1", value=Decimal("10"), unit="MWh", is_additive=True, group_key="D1"),
        AggregationInput(observation_id="V2", value=Decimal("20"), unit="MWh", is_additive=True, group_key="D1"),
        AggregationInput(observation_id="V3", value=Decimal("30"), unit="MWh", is_additive=True, group_key="D2"),
    )
    assert aggregate_sum(vols).value == Decimal("60")

    # Cumulative sum & rolling
    cum = aggregate_cumulative_sum(vols)
    assert tuple(r.value for r in cum) == (Decimal("10"), Decimal("30"), Decimal("60"))
    rolling = aggregate_rolling(vols, window_size=2, method=AggregationMethodKind.ARITHMETIC_MEAN)
    assert tuple(r.value for r in rolling) == (Decimal("15"), Decimal("25"))

    # Grouped & composite
    grouped = aggregate_by_group(vols, method=AggregationMethodKind.SUM)
    assert grouped["D1"].value == Decimal("30")
    assert grouped["D2"].value == Decimal("30")
    comp = compose_aggregation_results((grouped["D1"], grouped["D2"]), weights=(Decimal("1"), Decimal("1")))
    assert comp.value == Decimal("30")
    assert len(comp.included_observations) == 3


def test_section_31_2_pit_eligibility_missing_preliminary_currency_and_coverage_validation() -> None:
    # Currency mismatch is rejected
    ccy_mix = (
        AggregationInput(observation_id="C1", value=Decimal("50"), unit="USD/bbl", currency="USD"),
        AggregationInput(observation_id="C2", value=Decimal("50"), unit="EUR/bbl", currency="EUR"),
    )
    with pytest.raises(ValueError, match="Incompatible currencies"):
        aggregate_arithmetic_mean(ccy_mix)

    # Point-in-time filtering excludes future-available observation and marks aggregate PRELIMINARY
    pit_obs = (
        AggregationInput(
            observation_id="P1",
            value=Decimal("70"),
            unit="USD/bbl",
            currency="USD",
            available_at=_utc(2026, 6, 1, 18),
            status=ObservationStatus.FINAL,
        ),
        AggregationInput(
            observation_id="P2",
            value=Decimal("80"),
            unit="USD/bbl",
            currency="USD",
            available_at=_utc(2026, 6, 2, 18),
            status=ObservationStatus.PRELIMINARY,
        ),
        AggregationInput(
            observation_id="P3",
            value=None,  # Missing observation
            unit="USD/bbl",
            currency="USD",
        ),
    )

    # Missing raises under default policy=RAISE
    with pytest.raises(ValueError, match="Missing observation value"):
        aggregate_arithmetic_mean(pit_obs, as_of=_utc(2026, 6, 2, 20))

    # As of June 1 20:00, P2 is not yet available and P3 is missing -> only P1 included
    res_day1 = aggregate_arithmetic_mean(
        pit_obs,
        as_of=_utc(2026, 6, 1, 20),
        missing_policy=MissingObservationHandling.EXCLUDE,
    )
    assert res_day1.value == Decimal("70")
    assert res_day1.included_observations == ("P1",)
    assert len(res_day1.excluded_observations) == 2
    assert res_day1.coverage.count_coverage_ratio == Decimal("1") / Decimal("3")
    assert res_day1.status is ObservationStatus.PRELIMINARY
    assert res_day1.is_final is False

    val = validate_aggregation_result(res_day1, require_final=True, min_count_coverage=Decimal("0.5"))
    assert not val.is_valid
    assert set(val.error_codes) == {"AGGREGATE_NOT_FINAL", "COUNT_COVERAGE_BELOW_THRESHOLD"}

    # Partial-period helper preserves expected_count and marks preliminary
    partial_res = aggregate_partial_period(pit_obs[:1], expected_count=5, as_of=_utc(2026, 6, 1, 20))
    assert partial_res.coverage.count_coverage_ratio == Decimal("0.2")
    assert partial_res.status is ObservationStatus.PRELIMINARY
