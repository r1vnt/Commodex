from datetime import date, time
from decimal import Decimal

import pytest

from commodex.core.conventions import benchmarks
from commodex.core.conventions.benchmarks import (
    BenchmarkAssessmentType,
    BenchmarkAveragingConvention,
    BenchmarkAveragingMethod,
    BenchmarkCessationPolicy,
    BenchmarkContext,
    BenchmarkConvention,
    BenchmarkCorrectionPolicy,
    BenchmarkFallbackPolicy,
    BenchmarkId,
    BenchmarkIdentifierSet,
    BenchmarkMethodologyConvention,
    BenchmarkPublicationConvention,
    BenchmarkReference,
    BenchmarkSeriesBinding,
    BenchmarkSubstitutionRule,
    BenchmarkValidationError,
    CessationAction,
    CessationTrigger,
    CorrectionTreatment,
    FallbackAction,
    FallbackStep,
    MethodologyId,
    MethodologyType,
    ProviderId,
    PublicationTimingType,
    SubstitutionAdjustmentType,
    SubstitutionBasis,
    ensure_valid_benchmark_convention,
    validate_benchmark_convention,
)
from commodex.core.conventions.enums import ConventionFamily


def test_user_defined_benchmark_convention_and_data_provider_socket():
    # Arbitrary user-defined benchmark IDs with no bundled commercial registry required
    corr_policy = BenchmarkCorrectionPolicy(
        treatment=CorrectionTreatment.APPLY_WITHIN_WINDOW,
        revision_window_days=30,
        materiality_threshold=Decimal("0.01"),
        preserve_original_observation=True,
        generates_true_up=True,
    )
    assert corr_policy.should_apply_correction(days_since_publication=10, price_delta=Decimal("0.05")) is True
    assert corr_policy.should_apply_correction(days_since_publication=10, price_delta=Decimal("0.005")) is False
    assert corr_policy.should_apply_correction(days_since_publication=45, price_delta=Decimal("1.00")) is False

    fallback = BenchmarkFallbackPolicy(
        steps=(
            FallbackStep(priority=2, action=FallbackAction.SECONDARY_BENCHMARK, substitute_benchmark_id="USER-CUSTOM-ALT-CRUDE"),
            FallbackStep(priority=1, action=FallbackAction.PRIOR_OBSERVATION, max_lookback_days=5),
        ),
        max_consecutive_disrupted_days=5,
        escalate_to_cessation_after_days=20,
    )
    # Steps are automatically ordered by priority
    assert [s.priority for s in fallback.steps] == [1, 2]

    cessation = BenchmarkCessationPolicy(
        triggers=(
            CessationTrigger.OFFICIAL_DISCONTINUATION,
            CessationTrigger.NON_REPRESENTATIVE_DECLARATION,
        ),
        action=CessationAction.SUCCESSOR_BENCHMARK,
        successor_benchmark_id="USER-CUSTOM-SUCCESSOR-CRUDE",
        requires_written_notice=True,
    )

    sub_rule = BenchmarkSubstitutionRule(
        original_benchmark_id="USER-CUSTOM-NORTH-SEA-CRUDE",
        replacement_benchmark_id="USER-CUSTOM-SUCCESSOR-CRUDE",
        basis=SubstitutionBasis.PRE_AGREED_SUCCESSOR,
        adjustment_type=SubstitutionAdjustmentType.FIXED_SPREAD,
        spread_adjustment=Decimal("0.35"),
        effective_date=date(2027, 1, 1),
    )
    assert sub_rule.adjusted_replacement_price(Decimal("74.50")) == Decimal("74.85")

    id_set = BenchmarkIdentifierSet(
        benchmark_id="USER-CUSTOM-NORTH-SEA-CRUDE",
        provider_id="EXTERNAL-PRA-SOCKET",
        external_codes={"feed_symbol": "CUSTOM_NSC_001", "vendor_id": "V-9921"},
        aliases=("NSC-DATED",),
    )
    assert id_set.code_for("feed_symbol") == "CUSTOM_NSC_001"

    binding = BenchmarkSeriesBinding(
        benchmark_id="USER-CUSTOM-NORTH-SEA-CRUDE",
        provider_id="EXTERNAL-PRA-SOCKET",
        series_key="feed://pra/nsc_dated_mid",
        price_field="mid",
        quotation_unit="bbl",
        quotation_currency="USD",
    )
    assert binding.series_key == "feed://pra/nsc_dated_mid"

    conv = BenchmarkConvention(
        benchmark_id="USER-CUSTOM-NORTH-SEA-CRUDE",
        provider_id="EXTERNAL-PRA-SOCKET",
        methodology_id="MOC-1630-LDN",
        commodity_id="crude_oil",
        grade_id="NORTH_SEA_LIGHT_SWEET",
        location_id="NORTH_SEA_FOB",
        quotation_unit="bbl",
        quotation_currency="USD",
        assessment_calendar_id="PRA_LONDON_OIL",
        publication_calendar_id="PRA_LONDON_OIL_PUB",
        correction_policy=corr_policy,
        fallback_policy=fallback,
        cessation_policy=cessation,
        effective_from=date(2025, 1, 1),
        effective_to=date(2030, 12, 31),
        methodology=BenchmarkMethodologyConvention(
            methodology_id="MOC-1630-LDN",
            methodology_type=MethodologyType.MARKET_ON_CLOSE,
            assessment_type=BenchmarkAssessmentType.OUTRIGHT,
            pricing_window_start=time(16, 0),
            pricing_window_end=time(16, 30),
            timezone="Europe/London",
        ),
        averaging=BenchmarkAveragingConvention(
            method=BenchmarkAveragingMethod.ARITHMETIC_MEAN,
            average_decimal_places=3,
        ),
        publication=BenchmarkPublicationConvention(
            assessment_calendar_id="PRA_LONDON_OIL",
            publication_calendar_id="PRA_LONDON_OIL_PUB",
            timing_type=PublicationTimingType.SAME_DAY,
            expected_publication_time=time(18, 0),
            timezone="Europe/London",
        ),
        substitutions=(sub_rule,),
        identifiers=id_set,
    )
    assert conv.family is ConventionFamily.BENCHMARK
    assert conv.benchmark_id == BenchmarkId("USER-CUSTOM-NORTH-SEA-CRUDE")
    assert conv.provider_id == ProviderId("EXTERNAL-PRA-SOCKET")
    assert conv.methodology_id == MethodologyId("MOC-1630-LDN")
    assert conv.is_effective_on(date(2026, 6, 1)) is True
    assert conv.is_effective_on(date(2024, 12, 31)) is False
    assert ensure_valid_benchmark_convention(conv) is conv

    ref = conv.reference
    assert isinstance(ref, BenchmarkReference)
    assert ref.to_convention_reference().convention_id == conv.convention_id

    ctx = BenchmarkContext(
        benchmark_id=conv.benchmark_id,
        provider_id=conv.provider_id,
        commodity_id="crude_oil",
        currency="usd",
        as_of=date(2026, 6, 1),
    )
    assert ctx.to_convention_context().contract_spec["benchmark_id"] == "USER-CUSTOM-NORTH-SEA-CRUDE"


def test_benchmark_averaging_handles_negative_prices_weights_median_and_trimmed():
    # Arithmetic mean with negative commodity prices (e.g. negative power/WTI)
    arith = BenchmarkAveragingConvention(
        method=BenchmarkAveragingMethod.ARITHMETIC_MEAN,
        average_decimal_places=2,
    )
    assert arith.aggregate([Decimal("-10.00"), Decimal("5.00"), Decimal("20.00")]) == Decimal("5.00")

    vwap = BenchmarkAveragingConvention(method=BenchmarkAveragingMethod.VOLUME_WEIGHTED)
    assert vwap.aggregate(
        [Decimal("100"), Decimal("110")],
        weights=[Decimal("3"), Decimal("1")],
    ) == Decimal("102.5")

    med = BenchmarkAveragingConvention(method=BenchmarkAveragingMethod.MEDIAN)
    assert med.aggregate([Decimal("10"), Decimal("2"), Decimal("100"), Decimal("4")]) == Decimal("7")

    trimmed = BenchmarkAveragingConvention(
        method=BenchmarkAveragingMethod.TRIMMED_MEAN,
        trim_fraction_low=Decimal("0.2"),
        trim_fraction_high=Decimal("0.2"),
    )
    # 5 obs -> drops lowest 1 and highest 1 -> mean of [10, 20, 30] = 20
    assert trimmed.aggregate([Decimal("-999"), Decimal("10"), Decimal("20"), Decimal("30"), Decimal("999")]) == Decimal("20")


def test_validation_catches_cross_field_conflicts_and_public_exports():
    bad = BenchmarkConvention(
        benchmark_id="BM-A",
        provider_id="PROV-1",
        methodology_id="METH-1",
        commodity_id="natural_gas",
        quotation_unit="MMBtu",
        quotation_currency="USD",
        assessment_calendar_id="CAL-A",
        publication_calendar_id="CAL-PUB",
        correction_policy=BenchmarkCorrectionPolicy(treatment=CorrectionTreatment.IGNORE_REVISIONS),
        fallback_policy=BenchmarkFallbackPolicy(
            steps=(
                FallbackStep(
                    priority=1,
                    action=FallbackAction.SECONDARY_BENCHMARK,
                    substitute_benchmark_id="BM-A",
                ),
            )
        ),
        cessation_policy=BenchmarkCessationPolicy(
            action=CessationAction.SUCCESSOR_BENCHMARK,
            successor_benchmark_id=None,
        ),
        methodology=BenchmarkMethodologyConvention(methodology_id="METH-WRONG"),
        publication=BenchmarkPublicationConvention(
            assessment_calendar_id="CAL-WRONG",
            publication_calendar_id="CAL-PUB-WRONG",
        ),
        identifiers=BenchmarkIdentifierSet(benchmark_id="BM-OTHER", provider_id="PROV-OTHER"),
        substitutions=(
            BenchmarkSubstitutionRule(
                original_benchmark_id="BM-OTHER",
                replacement_benchmark_id="BM-B",
            ),
        ),
    )
    issues = validate_benchmark_convention(bad)
    assert len(issues) == 8
    with pytest.raises(BenchmarkValidationError):
        ensure_valid_benchmark_convention(bad)

    for symbol in benchmarks.__all__:
        assert hasattr(benchmarks, symbol)
