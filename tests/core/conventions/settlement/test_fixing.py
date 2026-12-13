from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from commodex.core.conventions import settlement
from commodex.core.conventions.settlement import (
    AveragingMethod,
    BenchmarkSubstitutionRule,
    DisruptionPolicy,
    FixingAnchorRule,
    FixingAnchorType,
    FixingConvention,
    FixingMode,
    FixingObservation,
    FixingStatus,
    MissingFixingPolicy,
    SettlementPeriod,
    calculate_settlement_average,
    fixing,
    is_observation_eligible_at,
    resolve_fixings,
)


@pytest.mark.parametrize("name", fixing.__all__)
def test_public_exports(name):
    assert name in settlement.__all__
    assert getattr(settlement, name) is getattr(fixing, name)


def test_point_in_time_preliminary_final_and_corrected_observations():
    conv = FixingConvention(
        benchmark_id="PLATTS-DATED-BRENT",
        mode=FixingMode.SINGLE_FIXING,
        allow_preliminary=True,
        prefer_corrected=True,
    )
    d = date(2026, 6, 10)
    t_prelim = datetime(2026, 6, 10, 16, 30, tzinfo=UTC)
    t_final = datetime(2026, 6, 10, 18, 0, tzinfo=UTC)
    t_corr = datetime(2026, 6, 11, 9, 0, tzinfo=UTC)

    obs = [
        FixingObservation("PLATTS-DATED-BRENT", d, Decimal("78.10"), status=FixingStatus.PRELIMINARY, published_at=t_prelim, revision=0),
        FixingObservation("PLATTS-DATED-BRENT", d, Decimal("78.25"), status=FixingStatus.FINAL, published_at=t_final, revision=0),
        FixingObservation("PLATTS-DATED-BRENT", d, Decimal("78.40"), status=FixingStatus.CORRECTED, published_at=t_corr, revision=1),
    ]

    # Point-in-time at 17:00 UTC -> only preliminary is known (no look-ahead!)
    r_prelim = resolve_fixings(
        conv, expected_dates=[d], observations=obs, as_of=datetime(2026, 6, 10, 17, 0, tzinfo=UTC)
    )
    assert r_prelim.resolved_fixings[0].price == Decimal("78.10")
    assert r_prelim.is_provisional is True
    assert r_prelim.has_corrections is False

    # Point-in-time at 19:00 UTC -> final is known, correction is NOT yet known
    r_final = resolve_fixings(
        conv, expected_dates=[d], observations=obs, as_of=datetime(2026, 6, 10, 19, 0, tzinfo=UTC)
    )
    assert r_final.resolved_fixings[0].price == Decimal("78.25")
    assert r_final.is_provisional is False
    assert r_final.has_corrections is False

    # Point-in-time next day after correction -> corrected supersedes final
    r_corr = resolve_fixings(
        conv, expected_dates=[d], observations=obs, as_of=datetime(2026, 6, 11, 10, 0, tzinfo=UTC)
    )
    assert r_corr.resolved_fixings[0].price == Decimal("78.40")
    assert r_corr.has_corrections is True
    assert r_corr.resolved_fixings[0].is_corrected is True

    # Preliminary disallowed when allow_preliminary=False
    assert not is_observation_eligible_at(obs[0], as_of=datetime(2026, 6, 10, 17, 0, tzinfo=UTC), allow_preliminary=False)


def test_anchored_windows_and_multiple_fixings_bridge_to_averaging():
    for anchor in (
        FixingAnchorType.DELIVERY_DATE,
        FixingAnchorType.LOADING_DATE,
        FixingAnchorType.BILL_OF_LADING_DATE,
        FixingAnchorType.PUBLICATION_DATE,
    ):
        rule = FixingAnchorRule(anchor_type=anchor, offset_before=2, offset_after=2)
        assert rule.anchor_type is anchor

    # 5-day B/L pricing window (B/L - 2 to B/L + 2)
    bl_date = date(2026, 7, 15)
    window = SettlementPeriod(date(2026, 7, 13), date(2026, 7, 18))
    conv = FixingConvention(
        benchmark_id="PLATTS-DATED-BRENT",
        mode=FixingMode.SCHEDULED_WINDOW,
        anchor_rule=FixingAnchorRule(
            anchor_type=FixingAnchorType.BILL_OF_LADING_DATE, offset_before=2, offset_after=2
        ),
    )
    dates = [date(2026, 7, 13), date(2026, 7, 14), date(2026, 7, 15), date(2026, 7, 16), date(2026, 7, 17)]
    obs = [
        FixingObservation("PLATTS-DATED-BRENT", d, Decimal("70") + Decimal(i), publication_date=d)
        for i, d in enumerate(dates)
    ]
    res = resolve_fixings(conv, expected_dates=dates, observations=obs, anchor_date=bl_date, window=window)
    assert res.anchor_type is FixingAnchorType.BILL_OF_LADING_DATE
    assert res.anchor_date == bl_date
    assert len(res.resolved_fixings) == 5

    avg = calculate_settlement_average(AveragingMethod.ARITHMETIC_MEAN, res.to_averaging_observations())
    assert avg.price == Decimal("72")

    # Date outside window rejected
    with pytest.raises(ValueError, match="outside scheduled window"):
        resolve_fixings(
            conv, expected_dates=[date(2026, 7, 18)], observations=obs, window=window
        )


def test_missing_fixing_policies_carry_forward_skip_defer_and_substitute():
    d1, d2 = date(2026, 6, 1), date(2026, 6, 2)
    obs = [
        FixingObservation("BM-A", d1, Decimal("50.00")),
        FixingObservation("BM-B", d2, Decimal("52.00")),
    ]

    # ERROR
    with pytest.raises(ValueError, match="Missing eligible fixing"):
        resolve_fixings(
            FixingConvention("BM-A", mode=FixingMode.MULTIPLE_FIXINGS, missing_policy=MissingFixingPolicy.ERROR),
            expected_dates=[d1, d2],
            observations=obs,
        )

    # CARRY_FORWARD
    r_cf = resolve_fixings(
        FixingConvention("BM-A", mode=FixingMode.MULTIPLE_FIXINGS, missing_policy=MissingFixingPolicy.CARRY_FORWARD),
        expected_dates=[d1, d2],
        observations=obs,
    )
    assert r_cf.resolved_fixings[1].price == Decimal("50.00")
    assert r_cf.resolved_fixings[1].is_carried_forward is True
    assert r_cf.resolved_fixings[1].source_fixing_date == d1

    # SKIP with min_required_fixings
    r_skip = resolve_fixings(
        FixingConvention("BM-A", mode=FixingMode.MULTIPLE_FIXINGS, missing_policy=MissingFixingPolicy.SKIP, min_required_fixings=1),
        expected_dates=[d1, d2],
        observations=obs,
    )
    assert len(r_skip.resolved_fixings) == 1
    assert r_skip.missing_dates == (d2,)

    with pytest.raises(ValueError, match="min_required_fixings"):
        resolve_fixings(
            FixingConvention("BM-A", mode=FixingMode.MULTIPLE_FIXINGS, missing_policy=MissingFixingPolicy.SKIP, min_required_fixings=2),
            expected_dates=[d1, d2],
            observations=obs,
        )

    # DEFER
    r_defer = resolve_fixings(
        FixingConvention("BM-A", mode=FixingMode.MULTIPLE_FIXINGS, missing_policy=MissingFixingPolicy.DEFER),
        expected_dates=[d1, d2],
        observations=obs,
    )
    assert r_defer.is_complete is False
    assert r_defer.is_provisional is True
    assert r_defer.missing_dates == (d2,)

    # SUBSTITUTE_BENCHMARK with spread adjustment
    sub_rule = BenchmarkSubstitutionRule(
        primary_benchmark_id="BM-A",
        substitute_benchmark_ids=("BM-B",),
        spread_adjustment=Decimal("-0.50"),
    )
    r_sub = resolve_fixings(
        FixingConvention(
            "BM-A",
            mode=FixingMode.MULTIPLE_FIXINGS,
            missing_policy=MissingFixingPolicy.SUBSTITUTE_BENCHMARK,
            substitution_rule=sub_rule,
        ),
        expected_dates=[d1, d2],
        observations=obs,
    )
    assert r_sub.used_substitution is True
    assert r_sub.resolved_fixings[1].benchmark_id == "BM-B"
    assert r_sub.resolved_fixings[1].price == Decimal("51.50")


def test_disrupted_fixing_periods_postpone_fallback_and_provisional():
    d_disrupted = date(2026, 6, 3)
    d_postponed = date(2026, 6, 5)
    obs = [
        FixingObservation("WTI-IDX", d_disrupted, Decimal("70"), disrupted=True),
        FixingObservation("WTI-IDX", d_postponed, Decimal("71.25"), replacement_for_date=d_disrupted),
        FixingObservation("BRENT-IDX", d_disrupted, Decimal("74.00")),
    ]

    # POSTPONE within max_disruption_days=3 succeeds
    r_post = resolve_fixings(
        FixingConvention("WTI-IDX", disruption_policy=DisruptionPolicy.POSTPONE, max_disruption_days=3),
        expected_dates=[d_disrupted],
        observations=obs,
    )
    assert r_post.disrupted_dates == (d_disrupted,)
    assert r_post.resolved_fixings[0].is_postponed is True
    assert r_post.resolved_fixings[0].source_fixing_date == d_postponed
    assert r_post.resolved_fixings[0].price == Decimal("71.25")

    # POSTPONE exceeding max_disruption_days=1 fails
    with pytest.raises(ValueError, match="No eligible postponed fixing"):
        resolve_fixings(
            FixingConvention("WTI-IDX", disruption_policy=DisruptionPolicy.POSTPONE, max_disruption_days=1),
            expected_dates=[d_disrupted],
            observations=obs,
        )

    # FALLBACK_BENCHMARK during disruption
    r_fb = resolve_fixings(
        FixingConvention(
            "WTI-IDX",
            disruption_policy=DisruptionPolicy.FALLBACK_BENCHMARK,
            substitution_rule=BenchmarkSubstitutionRule("WTI-IDX", ("BRENT-IDX",), spread_adjustment=Decimal("-2.50")),
        ),
        expected_dates=[d_disrupted],
        observations=obs,
    )
    assert r_fb.used_substitution is True
    assert r_fb.resolved_fixings[0].price == Decimal("71.50")
