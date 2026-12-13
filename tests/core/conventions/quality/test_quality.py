from datetime import date
from decimal import Decimal

import pytest

from commodex.core.conventions import QualityConventionProtocol, quality
from commodex.core.conventions.quality import (
    COMMODITY_QUALITY_PROFILES,
    AssayRecord,
    AssayStage,
    CommodityQualitySector,
    GradeDefinition,
    GradeMatchStatus,
    PiecewiseBand,
    QualityAdjustmentMode,
    QualityAdjustmentRule,
    QualityConvention,
    QualityMeasurementBasis,
    QualityMeasurementBasisRule,
    QualityPenaltyRule,
    QualityPremiumRule,
    QualityRejectionRule,
    QualitySpecification,
    QualitySubstitutionGrade,
    QualitySubstitutionRule,
    QualityToleranceRule,
    QualityValidationError,
    RejectionAction,
    SplittingLimitRule,
    classify_grade,
    evaluate_quality_adjustment,
    get_commodity_quality_profile,
    is_within_quality_tolerance,
    resolve_splitting_limit_assay,
    validate_quality_convention,
    validate_quality_measurements,
    validate_quality_substitution,
)


def test_all_nineteen_commodity_sectors_have_threshold_free_profiles():
    expected = (
        "CRUDE_OIL",
        "REFINED_PRODUCTS",
        "NATURAL_GAS",
        "LNG",
        "COAL",
        "IRON_ORE",
        "COPPER_CONCENTRATES",
        "PRECIOUS_METALS",
        "STEEL",
        "GRAINS",
        "COFFEE",
        "COCOA",
        "SUGAR",
        "COTTON",
        "DAIRY",
        "FERTILISERS",
        "FORESTRY",
        "WATER",
        "ENVIRONMENTAL_PRODUCTS",
    )
    assert tuple(s.name for s in CommodityQualitySector) == expected
    assert set(COMMODITY_QUALITY_PROFILES) == set(CommodityQualitySector)
    for sector in CommodityQualitySector:
        profile = get_commodity_quality_profile(sector)
        assert len(profile.attributes) >= 2
        # Converting a template without explicit thresholds leaves thresholds None (no hardcoded limits!)
        spec = profile.attributes[0].to_specification()
        assert spec.target_value is None
        assert spec.minimum_value is None
        assert spec.maximum_value is None


def test_all_six_adjustment_types_and_quality_specification_model():
    # 1. Additive premium (iron ore Fe > 62% earns +$1.50 per 1% Fe)
    prem_rule = QualityAdjustmentRule(
        mode=QualityAdjustmentMode.ADDITIVE_PREMIUM,
        premium_rule=QualityPremiumRule(
            threshold=Decimal("62"),
            rate_per_step=Decimal("1.50"),
            step_size=Decimal("1"),
            higher_is_better=True,
            adjustment_unit="USD/dmt",
        ),
    )
    assert evaluate_quality_adjustment(prem_rule, Decimal("64")).value == Decimal("3.00")

    # 2. Additive penalty (sulphur > 0.50% penalised -$0.20 per 0.10%)
    pen_rule = QualityAdjustmentRule(
        mode=QualityAdjustmentMode.ADDITIVE_PENALTY,
        penalty_rule=QualityPenaltyRule(
            threshold=Decimal("0.50"),
            rate_per_step=Decimal("0.20"),
            step_size=Decimal("0.10"),
            penalise_above=True,
            adjustment_unit="USD/bbl",
        ),
    )
    assert evaluate_quality_adjustment(pen_rule, Decimal("0.80")).value == Decimal("-0.60")

    # 3. Multiplicative factor (linear calorific scaling around target)
    mult_rule = QualityAdjustmentRule(
        mode=QualityAdjustmentMode.MULTIPLICATIVE_FACTOR,
        factor=Decimal("1"),
        factor_slope=Decimal("0.01"),
    )
    res_mult = evaluate_quality_adjustment(mult_rule, Decimal("63"), target_value=Decimal("62"))
    assert res_mult.is_multiplicative is True
    assert res_mult.value == Decimal("1.01")

    # 4. Piecewise adjustment bands
    pw_rule = QualityAdjustmentRule(
        mode=QualityAdjustmentMode.PIECEWISE,
        adjustment_unit="USD/mt",
        bands=(
            PiecewiseBand(Decimal("0"), Decimal("10"), flat_adjustment=Decimal("0")),
            PiecewiseBand(Decimal("10"), Decimal("15"), flat_adjustment=Decimal("-2.00"), rate_per_unit=Decimal("-0.50"), reference_value=Decimal("10")),
        ),
    )
    assert evaluate_quality_adjustment(pw_rule, Decimal("12")).value == Decimal("-3.00")

    # 5. Threshold-based adjustment
    thresh_rule = QualityAdjustmentRule(
        mode=QualityAdjustmentMode.THRESHOLD,
        adjustment_unit="USD/mt",
        threshold=Decimal("4.0"),
        threshold_above=True,
        threshold_flat_adjustment=Decimal("-1.00"),
        threshold_rate_per_unit=Decimal("-2.00"),
    )
    assert evaluate_quality_adjustment(thresh_rule, Decimal("5.5")).value == Decimal("-4.00")

    # 6. User-defined custom formula
    custom_rule = QualityAdjustmentRule(
        mode=QualityAdjustmentMode.CUSTOM_FORMULA,
        adjustment_unit="USD/mt",
        formula=lambda m, t, params: (m - t) * params["k"] if t is not None else Decimal(0),
        parameters={"k": Decimal("2.5")},
    )
    assert evaluate_quality_adjustment(custom_rule, Decimal("14"), target_value=Decimal("12")).value == Decimal("5.0")

    # Exact QualitySpecification constructor signature
    spec = QualitySpecification(
        attribute_id="sulphur",
        measurement_unit="pct_wt",
        target_value=Decimal("0.40"),
        minimum_value=Decimal("0.00"),
        maximum_value=Decimal("0.50"),
        measurement_method="ASTM D4294",
        adjustment_rule=pen_rule,
        rejection_rule=QualityRejectionRule(maximum_limit=Decimal("1.00"), action=RejectionAction.REJECT),
    )
    conv = QualityConvention(
        convention_id="WTI-QUALITY",
        version="1",
        commodity_id="WTI",
        sector=CommodityQualitySector.CRUDE_OIL,
        specifications=(spec,),
        measurement_basis=QualityMeasurementBasisRule(QualityMeasurementBasis.STANDARD_CONDITIONS, "ASTM D4294"),
    )
    validate_quality_convention(conv)
    assert isinstance(conv, QualityConventionProtocol)

    # On-spec
    ev_on = conv.evaluate({"sulphur": Decimal("0.42")})
    assert ev_on.status is GradeMatchStatus.ON_SPEC
    assert ev_on.accepted is True
    assert ev_on.total_additive_adjustment == Decimal(0)

    # Off-spec adjustable (0.80% > max 0.50%, <= rejection 1.00%)
    ev_adj = conv.evaluate({"sulphur": Decimal("0.80")})
    assert ev_adj.status is GradeMatchStatus.OFF_SPEC_ADJUSTABLE
    assert ev_adj.accepted is True
    assert ev_adj.total_additive_adjustment == Decimal("-0.60")

    # Rejected (> 1.00%)
    with pytest.raises(QualityValidationError, match="rejected"):
        validate_quality_measurements(conv, {"sulphur": Decimal("1.20")})


def test_grading_splitting_limit_assays_tolerances_and_substitution():
    # Grading
    g1 = GradeDefinition(
        "GRADE-1",
        rank=1,
        specifications=(QualitySpecification("protein", "pct_wt", minimum_value=Decimal("12.5")),),
    )
    g2 = GradeDefinition(
        "GRADE-2",
        rank=2,
        specifications=(QualitySpecification("protein", "pct_wt", minimum_value=Decimal("11.0")),),
    )
    assert classify_grade({"protein": Decimal("13.0")}, [g2, g1]).matched_grade_id == "GRADE-1"
    down = classify_grade({"protein": Decimal("11.5")}, [g2, g1])
    assert down.matched_grade_id == "GRADE-2"
    assert down.status is GradeMatchStatus.DOWNGRADED

    # Assay splitting limits (Cu limit 0.30%, moisture limit 0.50%)
    seller = AssayRecord("S-1", AssayStage.LOAD_PORT, {"copper_grade": Decimal("28.40"), "moisture": Decimal("8.00")}, sample_date=date(2026, 6, 1))
    buyer = AssayRecord("B-1", AssayStage.DISCHARGE_PORT, {"copper_grade": Decimal("28.20"), "moisture": Decimal("9.00")}, sample_date=date(2026, 6, 20))
    umpire = AssayRecord("U-1", AssayStage.UMPIRE, {"copper_grade": Decimal("28.30"), "moisture": Decimal("8.60")}, laboratory="AHK")
    limits = (
        SplittingLimitRule("copper_grade", Decimal("0.30"), umpire_rule="middle_of_three"),
        SplittingLimitRule("moisture", Decimal("0.50"), umpire_rule="middle_of_three"),
    )
    resolved = resolve_splitting_limit_assay(seller, buyer, limits, umpire_assay=umpire)
    # Cu diff 0.20 <= 0.30 -> mean 28.30; moisture diff 1.00 > 0.50 -> middle_of_three(8.00, 9.00, 8.60) = 8.60
    assert resolved.resolved_measurements["copper_grade"] == Decimal("28.3")
    assert resolved.resolved_measurements["moisture"] == Decimal("8.60")
    assert resolved.umpire_invoked_attributes == ("moisture",)

    # Tolerance & Substitution
    tol = QualityToleranceRule("api_gravity", lower_tolerance=Decimal("1.0"), upper_tolerance=Decimal("2.0"))
    assert is_within_quality_tolerance(Decimal("39.5"), Decimal("40.0"), tol) is True
    assert is_within_quality_tolerance(Decimal("38.5"), Decimal("40.0"), tol) is False

    sub_rule = QualitySubstitutionRule(
        allowed=True,
        substitute_grades=(QualitySubstitutionGrade("BRENT-ALT", Decimal("-0.50"), "USD/bbl"),),
        requires_buyer_consent=True,
    )
    sub = validate_quality_substitution(sub_rule, "BRENT-ALT", buyer_consented=True)
    assert sub.price_differential == Decimal("-0.50")


def test_quality_package_all_exports_resolvable():
    for name in quality.__all__:
        assert hasattr(quality, name)
