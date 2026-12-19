"""Tests for Section 9 commodity benchmark observables (`commodex.instruments.observables.benchmarks`)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import importlib

import pytest

from commodex.core.calendar.types import DateRange, DeliveryPeriod
from commodex.core.conventions.benchmarks.identifiers import BenchmarkId
from commodex.core.conventions.types import EffectivePeriod
from commodex.instruments.observables.benchmarks import (
    AssessmentDiscoveryBasis,
    AssessmentRangeObservation,
    BenchmarkAssessmentType,
    BenchmarkCessationPolicy,
    BenchmarkCorrectionPolicy,
    BenchmarkDefinition,
    BenchmarkDefinitionRegistry,
    BenchmarkFallbackPolicy,
    BenchmarkLifecycleStatus,
    BenchmarkObservableReference,
    BenchmarkSector,
    BenchmarkSubstitutionRule,
    CalculatedAssessmentInputs,
    CessationAction,
    CessationTrigger,
    CorrectionTreatment,
    DeliveryBasis,
    FallbackAction,
    FallbackStep,
    MethodologyType,
    ProviderBenchmarkMapping,
    ProviderMappingRegistry,
    PublicationStatus,
    SubstitutionAdjustmentType,
    SubstitutionBasis,
    SurveyPanelMetadata,
    TransactionEvidence,
    apply_benchmark_correction,
    apply_benchmark_substitution,
    assessment_to_price_observation,
    compute_range_midpoint,
    compute_range_width,
    create_assessment_range,
    create_benchmark_assessment,
    create_calculated_assessment,
    create_differential_assessment,
    create_forward_assessment,
    create_methodology,
    create_outright_assessment,
    create_physical_assessment,
    create_survey_based_assessment,
    create_transaction_based_assessment,
    evaluate_cessation_response,
    is_benchmark_discontinued_as_of,
    is_methodology_effective,
    is_official_assessment,
    is_publication_delayed,
    is_published_as_of,
    is_range_valid,
    methodology_changed,
    publication_delay,
    record_cessation_notice,
    record_publication,
    resolve_benchmark_fallback,
    resolve_benchmark_reference,
    resolve_differential_to_outright,
    validate_assessment_range,
    validate_benchmark_definition,
    validate_benchmark_observation,
)

BENCHMARK_MODULES = (
    "__init__",
    "base",
    "types",
    "enums",
    "reference",
    "methodology",
    "assessment",
    "publication",
    "assessment_range",
    "outright",
    "differential",
    "forward_assessment",
    "physical_assessment",
    "transaction_based",
    "survey_based",
    "calculated",
    "corrections",
    "fallback",
    "cessation",
    "substitution",
    "provider_mapping",
    "validation",
)


def test_all_twenty_two_benchmark_modules_importable_and_all_sectors_present() -> None:
    for mod in BENCHMARK_MODULES:
        target = (
            "commodex.instruments.observables.benchmarks"
            if mod == "__init__"
            else f"commodex.instruments.observables.benchmarks.{mod}"
        )
        assert importlib.import_module(target) is not None

    expected_sectors = {
        "crude_oil",
        "refined_products",
        "natural_gas",
        "lng",
        "power",
        "coal",
        "metals",
        "agriculture",
        "fertilisers",
        "chemicals",
        "freight",
        "environmental",
    }
    assert expected_sectors.issubset({s.value for s in BenchmarkSector})


def test_external_definition_registry_socket_and_provider_mapping_without_hardcoding() -> None:
    meth_v1 = create_methodology(
        "METH.CRUDE.MOC",
        version="1.0.0",
        methodology_type=MethodologyType.MARKET_ON_CLOSE,
        discovery_basis=AssessmentDiscoveryBasis.TRANSACTION_BASED,
        administrator="EXAMPLE_PRA",
        effective_period=EffectivePeriod(start=date(2025, 1, 1), end=date(2026, 12, 31)),
        minimum_transaction_count=3,
    )
    meth_v2 = create_methodology(
        "METH.CRUDE.MOC",
        version="2.0.0",
        methodology_type=MethodologyType.TRANSACTION_WEIGHTED,
        discovery_basis=AssessmentDiscoveryBasis.TRANSACTION_BASED,
        administrator="EXAMPLE_PRA",
        effective_period=EffectivePeriod(start=date(2027, 1, 1), end=None),
        minimum_transaction_count=5,
    )
    assert is_methodology_effective(meth_v1, date(2026, 6, 1)) is True
    assert is_methodology_effective(meth_v1, date(2027, 1, 1)) is False
    assert methodology_changed(meth_v1, meth_v2) is True

    corr_pol = BenchmarkCorrectionPolicy(
        treatment=CorrectionTreatment.APPLY_WITHIN_WINDOW,
        revision_window_days=30,
        generates_true_up=True,
    )
    fb_pol = BenchmarkFallbackPolicy(
        steps=(
            FallbackStep(priority=1, action=FallbackAction.PRIOR_OBSERVATION, max_lookback_days=3),
            FallbackStep(
                priority=2,
                action=FallbackAction.SECONDARY_BENCHMARK,
                substitute_benchmark_id="BM.CRUDE.ALT",
                spread_adjustment=Decimal("0.15"),
            ),
        )
    )
    cess_pol = BenchmarkCessationPolicy(
        triggers=(CessationTrigger.OFFICIAL_DISCONTINUATION,),
        action=CessationAction.SUCCESSOR_BENCHMARK,
        successor_benchmark_id="BM.CRUDE.SUCCESSOR",
    )

    defn = BenchmarkDefinition(
        benchmark_id="BM.CRUDE.NORTH_SEA.DATED",
        administrator="EXAMPLE_PRA",
        provider_id="VENDOR_FEED_A",
        methodology_id="METH.CRUDE.MOC",
        methodology_version="2.0.0",
        methodology=meth_v2,
        commodity="crude_oil",
        sector=BenchmarkSector.CRUDE_OIL,
        grade="LIGHT_SWEET_GRADE_A",
        location="NORTH_SEA",
        delivery_basis=DeliveryBasis.FOB,
        quotation_currency="USD",
        quotation_unit="bbl",
        assessment_window="16:00-16:30 Europe/London",
        publication_calendar="CAL.LONDON_ENERGY",
        delivery_period="10-30_DAYS_AHEAD",
        assessment_type=BenchmarkAssessmentType.OUTRIGHT,
        correction_policy=corr_pol,
        fallback_reference="BM.CRUDE.ALT",
        fallback_policy=fb_pol,
        cessation_policy=cess_pol,
        effective_period=EffectivePeriod(start=date(2027, 1, 1), end=None),
    )

    val_res = validate_benchmark_definition(
        defn,
        require_registered_unit=True,
        require_publication_calendar=True,
        require_governance_policies=True,
    )
    assert val_res.is_valid is True

    # Empty by default (no hardcoded PRA series)
    registry = BenchmarkDefinitionRegistry()
    assert registry.list_definitions() == ()

    # Register definition and external custom provider socket
    registry.register(defn)

    class _CustomExternalProvider:
        @property
        def provider_id(self) -> str:
            return "EXTERNAL_INTERNAL_DB"

        def get_benchmark(self, benchmark_id: BenchmarkId | str, *, as_of_date: date | None = None):
            if str(benchmark_id) == "BM.LNG.DES_NE_ASIA":
                return BenchmarkDefinition(
                    benchmark_id="BM.LNG.DES_NE_ASIA",
                    administrator="CUSTOM_ADMIN",
                    provider_id="EXTERNAL_INTERNAL_DB",
                    methodology_version="1.0.0",
                    commodity="lng",
                    sector=BenchmarkSector.LNG,
                    delivery_basis=DeliveryBasis.DES,
                    location="NE_ASIA",
                    quotation_currency="USD",
                    quotation_unit="MMBtu",
                )
            return None

        def list_benchmarks(self, *, sector=None, commodity=None):
            item = self.get_benchmark("BM.LNG.DES_NE_ASIA")
            return (item,) if item is not None else ()

    registry.register_provider(_CustomExternalProvider())
    assert registry.get("BM.CRUDE.NORTH_SEA.DATED", as_of_date=date(2027, 3, 1)) == defn
    assert registry.get("BM.CRUDE.NORTH_SEA.DATED", as_of_date=date(2026, 6, 1)) is None
    lng_defn = registry.get("BM.LNG.DES_NE_ASIA")
    assert lng_defn is not None and lng_defn.sector is BenchmarkSector.LNG
    assert len(registry.list_definitions(sector=BenchmarkSector.LNG)) == 1

    ref = BenchmarkObservableReference(
        benchmark_id="BM.CRUDE.NORTH_SEA.DATED",
        methodology_version="2.0.0",
        provider_id="VENDOR_FEED_A",
        quotation_currency="USD",
        quotation_unit="bbl",
    )
    assert resolve_benchmark_reference(ref, registry, as_of_date=date(2027, 3, 1)) == defn
    obs_ref = ref.to_observable_reference()
    assert obs_ref.benchmark_id == "BM.CRUDE.NORTH_SEA.DATED"

    # External provider symbol mapping socket
    pmap = ProviderMappingRegistry()
    pmap.register(
        ProviderBenchmarkMapping(
            provider_id="VENDOR_FEED_A",
            external_symbol="SYM_CRUDE_001",
            benchmark_id="BM.CRUDE.NORTH_SEA.DATED",
            namespace="pra_feed",
            effective_period=EffectivePeriod(start=date(2027, 1, 1), end=None),
        )
    )
    assert (
        pmap.resolve_to_benchmark_id(
            "VENDOR_FEED_A", "SYM_CRUDE_001", namespace="pra_feed", as_of_date=date(2027, 5, 1)
        )
        == BenchmarkId("BM.CRUDE.NORTH_SEA.DATED")
    )
    assert len(pmap.resolve_to_external_symbols("BM.CRUDE.NORTH_SEA.DATED")) == 1


def test_assessment_types_ranges_differentials_and_publication_tracking() -> None:
    d = date(2027, 5, 10)
    pub_expected = datetime(2027, 5, 10, 17, 0, tzinfo=timezone.utc)
    pub_actual = datetime(2027, 5, 10, 17, 25, tzinfo=timezone.utc)

    # Outright + differential resolution
    basis = create_outright_assessment(
        "BM.CRUDE.DATED",
        reference_date=d,
        value=Decimal("82.40"),
        currency="USD",
        quotation_unit="bbl",
        published_at=pub_actual,
    )
    diff = create_differential_assessment(
        "BM.CRUDE.GRADE_B.DIFF",
        basis_benchmark_id="BM.CRUDE.DATED",
        reference_date=d,
        differential=Decimal("-1.15"),
        currency="USD",
        quotation_unit="bbl",
    )
    implied = resolve_differential_to_outright(basis, diff)
    assert implied.value == Decimal("81.25")
    assert implied.assessment_type is BenchmarkAssessmentType.OUTRIGHT
    assert is_official_assessment(basis) is True

    price_obs = assessment_to_price_observation(basis)
    assert price_obs.amount == Decimal("82.40")
    assert price_obs.currency == "USD"

    # Range assessment (valid & inverted)
    rng = create_assessment_range(
        "BM.COAL.FOB",
        reference_date=d,
        low=Decimal("112.00"),
        high=Decimal("114.50"),
        currency="USD",
        quotation_unit="t",
    )
    assert isinstance(rng, AssessmentRangeObservation)
    assert is_range_valid(rng) is True
    assert compute_range_midpoint(rng) == Decimal("113.25")
    assert compute_range_width(rng) == Decimal("2.50")
    assert validate_assessment_range(rng).is_valid is True

    inv = create_assessment_range(
        "BM.COAL.INV",
        reference_date=d,
        low=Decimal("120.00"),
        high=Decimal("115.00"),
        currency="USD",
        quotation_unit="t",
    )
    assert inv.is_inverted is True
    assert validate_assessment_range(inv).is_valid is False
    with pytest.raises(ValueError, match="inverted"):
        compute_range_midpoint(inv)

    # Forward, physical, transaction-based, survey-based, calculated assessments
    dp = DeliveryPeriod(
        interval=DateRange(start=date(2027, 6, 1), end=date(2027, 6, 30)),
        tenor_label="2027-06",
    )
    fwd = create_forward_assessment(
        "BM.GAS.HUB_A.M1",
        reference_date=d,
        delivery_period=dp,
        value=Decimal("32.10"),
        currency="EUR",
        quotation_unit="MWh",
    )
    assert fwd.delivery_period == dp

    phys = create_physical_assessment(
        "BM.IRON_ORE.62FE",
        reference_date=d,
        value=Decimal("108.50"),
        currency="USD",
        quotation_unit="t",
        delivery_basis=DeliveryBasis.CFR,
        location="QINGDAO",
        grade="62_FE_FINES",
    )
    assert phys.delivery_basis is DeliveryBasis.CFR and phys.location == "QINGDAO"

    tx = create_transaction_based_assessment(
        "BM.POWER.DA",
        reference_date=d,
        value=Decimal("64.20"),
        currency="EUR",
        quotation_unit="MWh",
        evidence=TransactionEvidence(transaction_count=42, total_volume=Decimal("18500"), volume_unit="MWh"),
    )
    assert tx.discovery_basis is AssessmentDiscoveryBasis.TRANSACTION_BASED
    assert tx.metadata["transaction_count"] == 42

    srv = create_survey_based_assessment(
        "BM.FERT.UREA.FOB",
        reference_date=d,
        value=Decimal("345.00"),
        currency="USD",
        quotation_unit="t",
        panel=SurveyPanelMetadata(respondent_count=12, submission_count=15, trimmed_outliers=2),
    )
    assert srv.discovery_basis is AssessmentDiscoveryBasis.SURVEY_BASED
    assert srv.metadata["respondent_count"] == 12

    calc = create_calculated_assessment(
        "BM.REFINED.NETBACK",
        reference_date=d,
        value=Decimal("715.25"),
        currency="USD",
        quotation_unit="t",
        inputs=CalculatedAssessmentInputs(
            formula_id="NETBACK.ROTTERDAM.V1",
            input_benchmark_ids=(BenchmarkId("BM.CRUDE.DATED"), BenchmarkId("BM.FREIGHT.TD3")),
        ),
    )
    assert calc.discovery_basis is AssessmentDiscoveryBasis.CALCULATED
    assert calc.metadata["formula_id"] == "NETBACK.ROTTERDAM.V1"

    # Publication tracking
    pub = record_publication(
        "BM.CRUDE.DATED",
        reference_date=d,
        status=PublicationStatus.PUBLISHED,
        publication_calendar="CAL.LONDON_ENERGY",
        expected_publication_time=pub_expected,
        actual_publication_time=pub_actual,
    )
    assert publication_delay(pub) == timedelta(minutes=25)
    assert is_publication_delayed(pub, grace_period=timedelta(minutes=15)) is True
    assert is_published_as_of(pub, as_of=datetime(2027, 5, 10, 17, 10, tzinfo=timezone.utc)) is False
    assert is_published_as_of(pub, as_of=datetime(2027, 5, 10, 17, 30, tzinfo=timezone.utc)) is True


def test_corrections_fallbacks_cessation_substitution_and_cross_validation() -> None:
    d0 = date(2027, 5, 7)
    d1 = date(2027, 5, 10)
    d2 = date(2027, 5, 11)

    orig = create_benchmark_assessment(
        "BM.CRUDE.A",
        reference_date=d1,
        value=Decimal("80.00"),
        currency="USD",
        quotation_unit="bbl",
        published_at=datetime(2027, 5, 10, 17, 0, tzinfo=timezone.utc),
    )

    # 1. Correction within window & above materiality vs outside window
    corr_pol = BenchmarkCorrectionPolicy(
        treatment=CorrectionTreatment.APPLY_WITHIN_WINDOW,
        revision_window_days=10,
        materiality_threshold=Decimal("0.05"),
        generates_true_up=True,
    )
    applied_rec = apply_benchmark_correction(
        orig,
        corrected_value=Decimal("80.25"),
        days_since_publication=2,
        policy=corr_pol,
        revised_at=datetime(2027, 5, 12, 10, 0, tzinfo=timezone.utc),
        reason="Trade reporting revision",
    )
    assert applied_rec.applied is True
    assert applied_rec.effective_observation.value == Decimal("80.25")
    assert applied_rec.original_observation.value == Decimal("80.00")
    assert applied_rec.generates_true_up is True

    late_rec = apply_benchmark_correction(
        orig,
        corrected_value=Decimal("80.25"),
        days_since_publication=15,
        policy=corr_pol,
    )
    assert late_rec.applied is False
    assert late_rec.effective_observation.value == Decimal("80.00")

    # 2. Fallback waterfall: prior observation -> secondary benchmark -> error
    fb_pol = BenchmarkFallbackPolicy(
        steps=(
            FallbackStep(priority=1, action=FallbackAction.PRIOR_OBSERVATION, max_lookback_days=2),
            FallbackStep(
                priority=2,
                action=FallbackAction.SECONDARY_BENCHMARK,
                substitute_benchmark_id="BM.CRUDE.B",
                spread_adjustment=Decimal("0.50"),
            ),
            FallbackStep(priority=3, action=FallbackAction.ERROR),
        )
    )
    prior_obs = create_outright_assessment(
        "BM.CRUDE.A", reference_date=d0, value=Decimal("79.50"), currency="USD", quotation_unit="bbl"
    )
    sec_obs = create_outright_assessment(
        "BM.CRUDE.B", reference_date=d1, value=Decimal("79.80"), currency="USD", quotation_unit="bbl"
    )
    # Gap between May 7 and May 10 is 3 days (> max_lookback_days=2), so falls through to step 2!
    fb_res = resolve_benchmark_fallback(
        "BM.CRUDE.A",
        reference_date=d1,
        policy=fb_pol,
        historical_observations=(prior_obs,),
        secondary_observations={"BM.CRUDE.B": sec_obs},
    )
    assert fb_res.action_taken is FallbackAction.SECONDARY_BENCHMARK
    assert fb_res.resolved_value == Decimal("80.30")
    assert fb_res.step_priority == 2

    # When neither prior nor secondary satisfies constraints, terminal ERROR triggers
    with pytest.raises(ValueError, match="terminal ERROR"):
        resolve_benchmark_fallback("BM.CRUDE.A", reference_date=d1, policy=fb_pol)

    # 3. Cessation notice & policy evaluation
    notice = record_cessation_notice(
        "BM.CRUDE.A",
        trigger=CessationTrigger.OFFICIAL_DISCONTINUATION,
        announcement_date=date(2027, 1, 15),
        effective_cessation_date=date(2027, 6, 30),
        action=CessationAction.SUCCESSOR_BENCHMARK,
        successor_benchmark_id="BM.CRUDE.SUCCESSOR",
    )
    assert is_benchmark_discontinued_as_of(notice, as_of_date=date(2027, 6, 29)) is False
    assert is_benchmark_discontinued_as_of(notice, as_of_date=date(2027, 6, 30)) is True

    cess_pol = BenchmarkCessationPolicy(
        triggers=(CessationTrigger.OFFICIAL_DISCONTINUATION,),
        action=CessationAction.SUCCESSOR_BENCHMARK,
        successor_benchmark_id="BM.CRUDE.SUCCESSOR",
    )
    triggered, action, succ = evaluate_cessation_response(notice, cess_pol)
    assert triggered is True
    assert action is CessationAction.SUCCESSOR_BENCHMARK
    assert succ == BenchmarkId("BM.CRUDE.SUCCESSOR")

    # 4. Substitution rule with fixed spread & effective-date guard
    sub_rule = BenchmarkSubstitutionRule(
        original_benchmark_id="BM.CRUDE.A",
        replacement_benchmark_id="BM.CRUDE.SUCCESSOR",
        basis=SubstitutionBasis.PRE_AGREED_SUCCESSOR,
        adjustment_type=SubstitutionAdjustmentType.FIXED_SPREAD,
        spread_adjustment=Decimal("0.35"),
        effective_date=date(2027, 7, 1),
    )
    repl_obs = create_outright_assessment(
        "BM.CRUDE.SUCCESSOR",
        reference_date=date(2027, 7, 2),
        value=Decimal("81.00"),
        currency="USD",
        quotation_unit="bbl",
    )
    sub_rec = apply_benchmark_substitution(sub_rule, repl_obs)
    assert sub_rec.adjusted_price == Decimal("81.35")

    early_obs = create_outright_assessment(
        "BM.CRUDE.SUCCESSOR",
        reference_date=date(2027, 6, 15),
        value=Decimal("81.00"),
        currency="USD",
        quotation_unit="bbl",
    )
    with pytest.raises(ValueError, match="not effective"):
        apply_benchmark_substitution(sub_rule, early_obs)

    # 5. Cross-validation against BenchmarkDefinition detects mismatches
    defn = BenchmarkDefinition(
        benchmark_id="BM.CRUDE.A",
        administrator="ADMIN",
        provider_id="PROV",
        methodology_version="1.0.0",
        commodity="crude_oil",
        quotation_currency="USD",
        quotation_unit="bbl",
        effective_period=EffectivePeriod(start=date(2027, 1, 1), end=date(2027, 12, 31)),
        lifecycle_status=BenchmarkLifecycleStatus.ACTIVE,
    )
    assert validate_benchmark_observation(orig, definition=defn, require_published=True).is_valid is True
    bad_ccy = create_outright_assessment(
        "BM.CRUDE.A", reference_date=d2, value=Decimal("80.00"), currency="EUR", quotation_unit="bbl"
    )
    bad_res = validate_benchmark_observation(bad_ccy, definition=defn)
    assert bad_res.is_valid is False
    assert "CURRENCY_MISMATCH" in bad_res.error_codes
