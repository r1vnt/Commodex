"""Comprehensive unit tests for Section 9 — Averaging & Asian Commodity Payoffs."""

from __future__ import annotations

import importlib
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.observables.aggregation.types import AggregationInput
from commodex.instruments.observables.enums import ObservationStatus
from commodex.instruments.observables.fixings import (
    FixingClassification,
    FixingRecord,
    FixingRequirement,
    FixingSeries,
    ResolvedFixingEntry,
)
from commodex.instruments.observables.types import ObservationKey
from commodex.instruments.payoffs.averaging import (
    AsianAverageStrikeCallPayoff,
    AsianAverageStrikePutPayoff,
    AsianCallPayoff,
    AsianPutPayoff,
    AveragePricePayoff,
    AverageSpreadPayoff,
    AverageStrikePayoff,
    AveragingMethod,
    AveragingWindowSpec,
    ContinuousIntegrationRule,
    ContinuousSamplePoint,
    MultipleWindowsAveragingPayoff,
    TrimmedRule,
    compute_arithmetic_average,
    compute_delivery_weighted_average,
    compute_geometric_average,
    compute_harmonic_average,
    compute_median_average,
    compute_quantity_weighted_average,
    compute_time_weighted_average,
    compute_trimmed_average,
    compute_volume_weighted_average,
    compute_weighted_average,
    decompose_partial_average,
    evaluate_asian_call_payoff,
    evaluate_asian_put_payoff,
    evaluate_continuous_average,
    evaluate_discrete_average,
    extract_outstanding_component,
    extract_realised_component,
    project_partial_average,
    validate_averaging_payoff,
)
from commodex.instruments.payoffs.enums import EvaluationStatus, PayoffRight
from commodex.instruments.payoffs.primitives import PrimitiveDomainError

ALL_23_SUBMODULES = (
    "base",
    "arithmetic",
    "geometric",
    "weighted",
    "volume_weighted",
    "quantity_weighted",
    "time_weighted",
    "delivery_weighted",
    "harmonic",
    "median",
    "trimmed",
    "average_price",
    "average_strike",
    "asian_call",
    "asian_put",
    "multiple_windows",
    "average_spread",
    "partial_fixing",
    "realised_component",
    "outstanding_component",
    "continuous",
    "discrete",
    "validation",
)


def test_all_24_averaging_modules_importable() -> None:
    root = importlib.import_module("commodex.instruments.payoffs.averaging")
    assert root is not None
    for name in ALL_23_SUBMODULES:
        mod = importlib.import_module(f"commodex.instruments.payoffs.averaging.{name}")
        assert mod is not None


# ---------------------------------------------------------------------------
# 9.2 & 9.3 — All 10 Averaging Methodologies backed by observables.aggregation
# ---------------------------------------------------------------------------


def test_all_ten_averaging_methodologies() -> None:
    # 1. Arithmetic
    ar = compute_arithmetic_average([Decimal("80"), Decimal("90"), Decimal("100")], unit="USD/bbl", currency="USD")
    assert ar.is_complete and ar.value == Decimal("90")

    # 2. Geometric (exp((1/n) * sum ln(S_i))): geometric mean of 4 and 9 is 6
    gm = compute_geometric_average([Decimal("4"), Decimal("9")], unit="USD/bbl", currency="USD")
    assert gm.is_complete and abs(gm.value - Decimal("6")) < Decimal("1e-24")  # type: ignore[operator]
    with pytest.raises(ValueError):
        compute_geometric_average([Decimal("-5"), Decimal("10")], unit="USD/bbl", currency="USD")

    # 3. Weighted
    wt = compute_weighted_average(
        [Decimal("50"), Decimal("100")],
        weights=[Decimal("1"), Decimal("3")],
        unit="EUR/MWh",
        currency="EUR",
    )
    assert wt.is_complete and wt.value == Decimal("87.5")

    # 4. Volume-weighted
    vw = compute_volume_weighted_average(
        [
            AggregationInput(observation_id="t1", value=Decimal("80"), unit="USD/bbl", currency="USD", volume=Decimal("100")),
            AggregationInput(observation_id="t2", value=Decimal("100"), unit="USD/bbl", currency="USD", volume=Decimal("300")),
        ]
    )
    assert vw.is_complete and vw.value == Decimal("95")

    # 5. Quantity-weighted
    qw = compute_quantity_weighted_average(
        [
            AggregationInput(observation_id="q1", value=Decimal("40"), unit="EUR/MWh", currency="EUR", quantity=Decimal("10")),
            AggregationInput(observation_id="q2", value=Decimal("80"), unit="EUR/MWh", currency="EUR", quantity=Decimal("30")),
        ]
    )
    assert qw.is_complete and qw.value == Decimal("70")

    # 6. Time-weighted
    tw = compute_time_weighted_average(
        [
            AggregationInput(observation_id="h1", value=Decimal("60"), unit="EUR/MWh", currency="EUR", duration_hours=Decimal("6")),
            AggregationInput(observation_id="h2", value=Decimal("100"), unit="EUR/MWh", currency="EUR", duration_hours=Decimal("18")),
        ]
    )
    assert tw.is_complete and tw.value == Decimal("90")

    # 7. Delivery-hour-weighted
    dw = compute_delivery_weighted_average(
        [
            AggregationInput(observation_id="d1", value=Decimal("50"), unit="EUR/MWh", currency="EUR", delivery_hours=Decimal("8")),
            AggregationInput(observation_id="d2", value=Decimal("80"), unit="EUR/MWh", currency="EUR", delivery_hours=Decimal("16")),
        ]
    )
    assert dw.is_complete and dw.value == Decimal("70")

    # 8. Harmonic: 2 / (1/2 + 1/6) = 2 / (4/6) = 3; rejects <= 0
    hm = compute_harmonic_average([Decimal("2"), Decimal("6")], unit="USD/bbl", currency="USD")
    assert hm.is_complete and abs(hm.value - Decimal("3")) < Decimal("1e-24")  # type: ignore[operator]
    with pytest.raises(PrimitiveDomainError):
        compute_harmonic_average([Decimal("0"), Decimal("6")])

    # 9. Median
    md = compute_median_average([Decimal("10"), Decimal("100"), Decimal("20")], unit="USD/bbl", currency="USD")
    assert md.is_complete and md.value == Decimal("20")

    # 10. Trimmed (drop 1 lowest and 1 highest from [10, 80, 90, 100, 500] -> mean(80, 90, 100) = 90)
    tr = compute_trimmed_average(
        [Decimal("10"), Decimal("80"), Decimal("90"), Decimal("100"), Decimal("500")],
        rule=TrimmedRule(drop_lowest=1, drop_highest=1),
        unit="USD/bbl",
        currency="USD",
    )
    assert tr.is_complete and tr.value == Decimal("90")


# ---------------------------------------------------------------------------
# 9.4 — Partially Realised Average (FixingSeries integration — CRITICAL!)
# ---------------------------------------------------------------------------


def _build_partial_fixing_series(*, include_fourth_final: bool = False) -> FixingSeries:
    as_of = datetime(2026, 6, 15, 16, 0, tzinfo=timezone.utc)
    r1 = FixingRequirement(
        requirement_id="req-1",
        observable_reference="BRENT",
        observation_key=ObservationKey(observation_date=date(2026, 6, 1)),
        weight=Decimal("1"),
        required_unit="USD/bbl",
        required_currency="USD",
    )
    r2 = FixingRequirement(
        requirement_id="req-2",
        observable_reference="BRENT",
        observation_key=ObservationKey(observation_date=date(2026, 6, 2)),
        weight=Decimal("2"),
        required_unit="USD/bbl",
        required_currency="USD",
    )
    r3 = FixingRequirement(
        requirement_id="req-3",
        observable_reference="BRENT",
        observation_key=ObservationKey(observation_date=date(2026, 6, 3)),
        weight=Decimal("1"),
        required_unit="USD/bbl",
        required_currency="USD",
    )
    r4 = FixingRequirement(
        requirement_id="req-4",
        observable_reference="BRENT",
        observation_key=ObservationKey(observation_date=date(2026, 6, 4)),
        weight=Decimal("2"),
        required_unit="USD/bbl",
        required_currency="USD",
    )
    rec1 = FixingRecord(
        fixing_id="fix-1",
        observable_reference="BRENT",
        observation_key=r1.observation_key,
        value=Decimal("80"),
        unit="USD/bbl",
        currency="USD",
        classification=FixingClassification.FINAL,
        status=ObservationStatus.FINAL,
    )
    rec2 = FixingRecord(
        fixing_id="fix-2",
        observable_reference="BRENT",
        observation_key=r2.observation_key,
        value=Decimal("95"),
        unit="USD/bbl",
        currency="USD",
        classification=FixingClassification.FINAL,
        status=ObservationStatus.FINAL,
    )
    rec3 = FixingRecord(
        fixing_id="fix-3",
        observable_reference="BRENT",
        observation_key=r3.observation_key,
        value=Decimal("100"),
        unit="USD/bbl",
        currency="USD",
        classification=FixingClassification.PRELIMINARY,
        status=ObservationStatus.PRELIMINARY,
    )

    entries = [
        ResolvedFixingEntry(requirement=r1, classification=FixingClassification.FINAL, accepted_record=rec1),
        ResolvedFixingEntry(requirement=r2, classification=FixingClassification.FINAL, accepted_record=rec2),
        ResolvedFixingEntry(requirement=r3, classification=FixingClassification.PRELIMINARY, accepted_record=rec3),
    ]
    if include_fourth_final:
        rec4 = FixingRecord(
            fixing_id="fix-4",
            observable_reference="BRENT",
            observation_key=r4.observation_key,
            value=Decimal("110"),
            unit="USD/bbl",
            currency="USD",
            classification=FixingClassification.FINAL,
            status=ObservationStatus.FINAL,
        )
        entries.append(ResolvedFixingEntry(requirement=r4, classification=FixingClassification.FINAL, accepted_record=rec4))
    else:
        entries.append(ResolvedFixingEntry(requirement=r4, classification=FixingClassification.PENDING))

    return FixingSeries(series_id="brent-jun", observable_reference="BRENT", as_of=as_of, entries=tuple(entries))


def test_section_9_4_partial_fixing_decomposition_never_mistakes_known_for_final() -> None:
    partial_series = _build_partial_fixing_series(include_fourth_final=False)

    realised = extract_realised_component(partial_series)
    outstanding = extract_outstanding_component(partial_series)
    decomp = decompose_partial_average(partial_series, revision_policy="latest_available")

    # Verify all 7 Section 9.4 preserved attributes
    assert decomp.realised_weighted_sum == Decimal("370")  # 1*80 + 2*95 + 1*100
    assert decomp.realised_weight == Decimal("4")
    assert decomp.outstanding_requirements == ("req-4",)
    assert decomp.outstanding_weight == Decimal("2")
    assert decomp.expected_aggregate_denominator == Decimal("6")
    assert decomp.revision_policy == "latest_available"
    assert len(decomp.fixing_finality) == 4
    assert decomp.fixing_finality[2].status == "preliminary"
    assert decomp.fixing_finality[2].is_final is False

    # Known-only average is informational (370 / 4 = 92.5), NOT the final contractual average!
    assert realised.known_only_average == Decimal("92.5")
    assert outstanding.remaining_count == 1
    assert decomp.is_complete is False
    assert decomp.final_contractual_average is None

    # Scenario projection: (370 + 2*110) / 6 = 590 / 6
    proj = project_partial_average(partial_series, Decimal("110"))
    assert abs(proj - (Decimal("590") / Decimal("6"))) < Decimal("1e-24")

    # AveragePricePayoff on partial FixingSeries MUST return PARTIAL (value=None), NEVER final payoff!
    asian_call = AsianCallPayoff(
        payoff_id="brent-asian-jun",
        series_key="brent_fixings",
        strike_price=Decimal("85"),
        quantity=Decimal("1000"),
        averaging_method=AveragingMethod.WEIGHTED,
        currency="USD",
        price_unit="USD/bbl",
    )
    partial_res = asian_call.evaluate({"brent_fixings": partial_series})
    assert partial_res.status is EvaluationStatus.PARTIAL
    assert partial_res.value is None
    assert "req-4" in partial_res.unresolved_requirements

    # With 4th fixing present, require_all_final=True STILL blocks while req-3 is PRELIMINARY
    full_with_prelim = _build_partial_fixing_series(include_fourth_final=True)
    strict_call = AsianCallPayoff(
        payoff_id="brent-asian-strict",
        series_key="brent_fixings",
        strike_price=Decimal("85"),
        quantity=Decimal("1000"),
        averaging_method=AveragingMethod.WEIGHTED,
        currency="USD",
        price_unit="USD/bbl",
        require_all_final=True,
    )
    assert strict_call.evaluate({"brent_fixings": full_with_prelim}).status is EvaluationStatus.PARTIAL

    # With require_all_final=False, evaluates cleanly to Q * max(590/6 - 85, 0) = 1000 * 80/6
    res_ok = asian_call.evaluate({"brent_fixings": full_with_prelim})
    assert res_ok.status is EvaluationStatus.COMPLETE
    expected = Decimal("1000") * (Decimal("590") / Decimal("6") - Decimal("85"))
    assert abs(res_ok.value - expected) < Decimal("1e-20")  # type: ignore[operator]


# ---------------------------------------------------------------------------
# 9.2 Asian Options, Spreads, Continuous, Multiple Windows & Validation
# ---------------------------------------------------------------------------


def test_asian_call_put_average_strike_spread_continuous_multiple_windows_and_validation() -> None:
    # Fixed-strike Asian call & put
    c_res = evaluate_asian_call_payoff(
        observations=[Decimal("80"), Decimal("90"), Decimal("100")],
        strike_price=Decimal("85"),
        quantity=Decimal("1000"),
        currency="USD",
    )
    assert c_res.status is EvaluationStatus.COMPLETE and c_res.value == Decimal("5000")

    p_res = evaluate_asian_put_payoff(
        observations=[Decimal("70"), Decimal("80"), Decimal("90")],
        strike_price=Decimal("85"),
        quantity=Decimal("1000"),
        currency="USD",
    )
    assert p_res.status is EvaluationStatus.COMPLETE and p_res.value == Decimal("5000")

    # Average-strike Asian call & put: S_T = 95, A = 90 -> Call = 5 * Q, Put = 0
    asc = AsianAverageStrikeCallPayoff(
        payoff_id="asc-1",
        series_key="avg_series",
        terminal_price_key="S_T",
        quantity=Decimal("100"),
        currency="USD",
    )
    assert asc.evaluate({"avg_series": [Decimal("80"), Decimal("90"), Decimal("100")], "S_T": Decimal("95")}).value == Decimal("500")

    asp = AsianAverageStrikePutPayoff(
        payoff_id="asp-1",
        series_key="avg_series",
        terminal_price_key="S_T",
        quantity=Decimal("100"),
        currency="USD",
    )
    assert asp.evaluate({"avg_series": [Decimal("80"), Decimal("90"), Decimal("100")], "S_T": Decimal("82")}).value == Decimal("800")

    # Average-price crack spread option (ICE/CME style): mean(gasoline) - mean(crude) - K
    crack = AverageSpreadPayoff(
        payoff_id="crack-asian-call",
        primary_series_key="rbob",
        secondary_series_key="wti",
        strike_price=Decimal("12"),
        quantity=Decimal("1000"),
        currency="USD",
    )
    # mean(rbob)=100, mean(wti)=80 -> spread=20; max(20-12, 0)*1000 = 8000
    assert crack.evaluate(
        {"rbob": [Decimal("95"), Decimal("105")], "wti": [Decimal("78"), Decimal("82")]}
    ).value == Decimal("8000")

    # Multiple averaging windows
    mw = MultipleWindowsAveragingPayoff(
        payoff_id="multi-win-call",
        windows=(
            AveragingWindowSpec(window_id="w1", series_key="s1", weight=Decimal("1")),
            AveragingWindowSpec(window_id="w2", series_key="s2", weight=Decimal("3")),
        ),
        strike_price=Decimal("85"),
        quantity=Decimal("100"),
        currency="USD",
    )
    # w1 avg=80 (w=1), w2 avg=100 (w=3) -> combined = (80 + 300)/4 = 95 -> (95-85)*100 = 1000
    mw_res = mw.evaluate({"s1": [Decimal("70"), Decimal("90")], "s2": [Decimal("90"), Decimal("110")]})
    assert mw_res.status is EvaluationStatus.COMPLETE
    assert mw_res.value == Decimal("1000")
    assert len(mw_res.component_results) == 2

    # Continuous-time trapezoidal average over [0h: 80, 2h: 100, 6h: 100]
    # Trap integral = (90*2 + 100*4) / 6 = 580 / 6
    t0 = datetime(2026, 6, 1, 0, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 6, 1, 2, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 6, 1, 6, 0, tzinfo=timezone.utc)
    cont = evaluate_continuous_average(
        [
            ContinuousSamplePoint(t0, Decimal("80")),
            ContinuousSamplePoint(t1, Decimal("100")),
            ContinuousSamplePoint(t2, Decimal("100")),
        ],
        rule=ContinuousIntegrationRule.TRAPEZOIDAL,
        unit="EUR/MWh",
        currency="EUR",
    )
    assert cont.is_complete and abs(cont.value - (Decimal("580") / Decimal("6"))) < Decimal("1e-24")  # type: ignore[operator]

    # Discrete dispatch smoke check
    assert evaluate_discrete_average([Decimal("10"), Decimal("20")]).value == Decimal("15")

    # Validation checks
    assert validate_averaging_payoff(crack, raise_on_error=True).is_valid
    bad_geo = AveragePricePayoff(
        payoff_id="bad-geo",
        series_key="s",
        strike_price=Decimal("80"),
        quantity=Decimal("100"),
        averaging_method=AveragingMethod.GEOMETRIC,
        allow_negative_prices=True,
        currency="USD",
    )
    rep = validate_averaging_payoff(bad_geo)
    assert not rep.is_valid
    assert rep.issues[0].code == "INCOMPATIBLE_NEGATIVE_PRICE_DOMAIN"

    # Also verify AverageStrikePayoff & AveragePricePayoff direct types
    assert isinstance(asc, AverageStrikePayoff)
    assert isinstance(bad_geo, AveragePricePayoff)
