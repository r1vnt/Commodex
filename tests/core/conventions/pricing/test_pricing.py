from datetime import date
from decimal import Decimal

import pytest

from commodex.core.conventions import RoundingMode, pricing
from commodex.core.conventions.pricing import (
    AveragingConvention,
    AveragingMethod,
    AveragingObservation,
    BenchmarkDifferentialRule,
    CostComponent,
    CostPlusMarginMode,
    CostPlusRule,
    CustomPriceRule,
    DifferentialCategory,
    EscalationMechanism,
    EscalationRule,
    EscalationStep,
    FixedPriceRule,
    FloatingPriceRule,
    FloatingReferenceInput,
    FormulaComponent,
    LinearFormulaRule,
    PriceDifferential,
    PriceLimitKind,
    PriceLimitRule,
    PriceTier,
    PricingAveragingRule,
    PricingContext,
    PricingConvention,
    PricingFallbackAction,
    PricingFallbackRule,
    PricingMethod,
    PricingValidationError,
    PricingWindowAnchor,
    PricingWindowResolution,
    PricingWindowRule,
    ProvisionalPricingRule,
    TierPricingMode,
    TieredPriceRule,
    WindowBoundStyle,
    WindowOffsetUnit,
    apply_pricing_fallback,
    evaluate_pricing_convention,
    validate_pricing_convention,
)


def test_all_fifteen_pricing_methods_and_eleven_anchors_exist():
    expected_methods = (
        "FIXED_PRICE",
        "FLOATING_PRICE",
        "BENCHMARK_PLUS_DIFFERENTIAL",
        "AVERAGE_PRICE",
        "FORMULA_PRICE",
        "INDEX_LINKED_PRICE",
        "ESCALATING_PRICE",
        "LAGGED_INDEX_PRICE",
        "PROVISIONAL_PRICE",
        "TIERED_PRICE",
        "CAPPED_PRICE",
        "FLOORED_PRICE",
        "COLLARED_PRICE",
        "COST_PLUS_PRICE",
        "CUSTOM_PRICE",
    )
    assert tuple(m.name for m in PricingMethod) == expected_methods

    expected_anchors = (
        "TRADE_DATE",
        "DELIVERY_MONTH",
        "SHIPMENT_MONTH",
        "LOADING_DATE",
        "DISCHARGE_DATE",
        "BILL_OF_LADING_DATE",
        "FIRST_NOTICE_DATE",
        "EXPIRY_DATE",
        "INVOICE_DATE",
        "ASSESSMENT_PUBLICATION_DATE",
        "CUSTOM_EVENT",
    )
    assert tuple(a.name for a in PricingWindowAnchor) == expected_anchors

    for anchor in PricingWindowAnchor:
        if anchor is PricingWindowAnchor.CUSTOM_EVENT:
            rule = PricingWindowRule(anchor=anchor, custom_event_name="notice_of_readiness")
            assert rule.custom_event_name == "notice_of_readiness"
        else:
            rule = PricingWindowRule(anchor=anchor, offset_before=2, offset_after=2)
            assert rule.anchor is anchor

    # PricingWindowResolution binds the rule to calendar-calculated dates
    bl_rule = PricingWindowRule(
        anchor=PricingWindowAnchor.BILL_OF_LADING_DATE,
        offset_before=2,
        offset_after=2,
        calendar_id="PLATTS-LONDON",
    )
    resolution = PricingWindowResolution(
        rule=bl_rule,
        anchor_date=date(2026, 7, 15),
        observation_dates=[
            date(2026, 7, 13),
            date(2026, 7, 14),
            date(2026, 7, 15),
            date(2026, 7, 16),
            date(2026, 7, 17),
        ],
    )
    assert len(resolution.observation_dates) == 5
    assert resolution.calendar_id == "PLATTS-LONDON"


def test_fixed_floating_lagged_differential_and_average_pricing():
    # 1. Fixed price
    fixed_conv = PricingConvention(
        "P-FIXED",
        "1",
        PricingMethod.FIXED_PRICE,
        currency="USD",
        price_unit="USD/bbl",
        fixed_rule=FixedPriceRule(Decimal("74.50"), "USD", "USD/bbl", valid_from=date(2026, 1, 1)),
    )
    validate_pricing_convention(fixed_conv)
    assert evaluate_pricing_convention(
        fixed_conv, context=PricingContext(pricing_date=date(2026, 6, 1))
    ).price == Decimal("74.50")

    # 2. Floating & Index-linked
    float_conv = PricingConvention(
        "P-FLOAT",
        "1",
        PricingMethod.INDEX_LINKED_PRICE,
        currency="USD",
        price_unit="USD/MMBtu",
        floating_rule=FloatingPriceRule("HENRY-HUB", "USD", "USD/MMBtu", is_index_linked=True),
    )
    validate_pricing_convention(float_conv)
    assert evaluate_pricing_convention(
        float_conv,
        floating_reference=FloatingReferenceInput("HENRY-HUB", Decimal("3.45")),
    ).price == Decimal("3.45")

    # 3. Lagged index price (e.g. M-1 lagged index)
    lagged_conv = PricingConvention(
        "P-LAG",
        "1",
        PricingMethod.LAGGED_INDEX_PRICE,
        currency="EUR",
        price_unit="EUR/MWh",
        window_rule=PricingWindowRule(
            PricingWindowAnchor.DELIVERY_MONTH,
            bound_style=WindowBoundStyle.LAGGED_PERIOD,
            lag_periods=1,
            offset_unit=WindowOffsetUnit.MONTHS,
        ),
        floating_rule=FloatingPriceRule("TTF-MA", "EUR", "EUR/MWh", lag_periods=1, is_index_linked=True),
    )
    validate_pricing_convention(lagged_conv)
    assert evaluate_pricing_convention(
        lagged_conv,
        floating_reference=FloatingReferenceInput("TTF-MA", Decimal("32.10"), lag_periods_applied=1),
    ).price == Decimal("32.10")

    with pytest.raises(ValueError, match="lag_periods=1"):
        evaluate_pricing_convention(
            lagged_conv,
            floating_reference=FloatingReferenceInput("TTF-MA", Decimal("32.10"), lag_periods_applied=0),
        )

    # 4. Benchmark plus differential
    diff_conv = PricingConvention(
        "P-DIFF",
        "1",
        PricingMethod.BENCHMARK_PLUS_DIFFERENTIAL,
        currency="USD",
        price_unit="USD/bbl",
        differential_rule=BenchmarkDifferentialRule(
            "DATED-BRENT",
            "USD/bbl",
            differentials=[
                PriceDifferential.additive(DifferentialCategory.LOCATION, Decimal("1.50"), unit="USD/bbl"),
                PriceDifferential.additive(DifferentialCategory.QUALITY, Decimal("-0.40"), unit="USD/bbl"),
            ],
        ),
    )
    validate_pricing_convention(diff_conv)
    assert evaluate_pricing_convention(diff_conv, benchmark_price=Decimal("78.00")).price == Decimal("79.10")

    # 5. Average price
    avg_conv = PricingConvention(
        "P-AVG",
        "1",
        PricingMethod.AVERAGE_PRICE,
        currency="USD",
        price_unit="USD/bbl",
        averaging_rule=PricingAveragingRule(
            "DATED-BRENT",
            AveragingConvention(AveragingMethod.ARITHMETIC_MEAN, decimal_places=2, rounding_mode=RoundingMode.HALF_UP),
            min_observations=2,
        ),
    )
    validate_pricing_convention(avg_conv)
    avg_res = evaluate_pricing_convention(
        avg_conv,
        observations=[AveragingObservation(Decimal("70")), AveragingObservation(Decimal("73"))],
    )
    assert avg_res.price == Decimal("71.50")


def test_formula_escalation_tiered_cost_plus_provisional_limits_and_custom():
    # 6. Formula price (e.g. LNG oil-indexed: 0.145 * JCC + 0.50)
    lng_conv = PricingConvention(
        "P-LNG",
        "1",
        PricingMethod.FORMULA_PRICE,
        currency="USD",
        price_unit="USD/MMBtu",
        formula_rule=LinearFormulaRule(
            components=(FormulaComponent("JCC", Decimal("0.145")),),
            constant=Decimal("0.50"),
            currency="USD",
            price_unit="USD/MMBtu",
            decimal_places=3,
        ),
    )
    validate_pricing_convention(lng_conv)
    assert evaluate_pricing_convention(lng_conv, formula_inputs={"JCC": Decimal("80")}).price == Decimal("12.100")

    # 7. Escalating price (index ratio with 80% CPI pass-through + stepped schedule)
    esc_conv = PricingConvention(
        "P-ESC",
        "1",
        PricingMethod.ESCALATING_PRICE,
        currency="USD",
        price_unit="USD/mt",
        escalation_rule=EscalationRule(
            mechanism=EscalationMechanism.INDEX_RATIO,
            base_price=Decimal("100"),
            currency="USD",
            price_unit="USD/mt",
            index_id="US-CPI",
            base_index_value=Decimal("200"),
            pass_through_fraction=Decimal("0.80"),
        ),
    )
    validate_pricing_convention(esc_conv)
    # Index rises +10% (200 -> 220), 80% pass-through => +8% => 108.00
    assert evaluate_pricing_convention(esc_conv, current_index_value=Decimal("220")).price == Decimal("108.000")

    step_conv = PricingConvention(
        "P-STEP",
        "1",
        PricingMethod.ESCALATING_PRICE,
        currency="USD",
        price_unit="USD/mt",
        escalation_rule=EscalationRule(
            mechanism=EscalationMechanism.STEPPED_SCHEDULE,
            base_price=Decimal("100"),
            currency="USD",
            price_unit="USD/mt",
            steps=(EscalationStep(date(2027, 1, 1), Decimal("105")),),
        ),
    )
    assert evaluate_pricing_convention(
        step_conv, context=PricingContext(pricing_date=date(2027, 3, 1))
    ).price == Decimal("105")

    # 8. Tiered price (marginal vs. all-in volume)
    tiers = (
        PriceTier(Decimal("0"), Decimal("100"), Decimal("50")),
        PriceTier(Decimal("100"), None, Decimal("40")),
    )
    marginal_conv = PricingConvention(
        "P-TIER-M",
        "1",
        PricingMethod.TIERED_PRICE,
        currency="USD",
        price_unit="USD/mt",
        tiered_rule=TieredPriceRule(tiers, "mt", "USD", "USD/mt", mode=TierPricingMode.MARGINAL),
    )
    # 100 @ 50 + 100 @ 40 = 9000 / 200 = 45
    assert evaluate_pricing_convention(marginal_conv, quantity=Decimal("200")).price == Decimal("45")

    allin_conv = PricingConvention(
        "P-TIER-A",
        "1",
        PricingMethod.TIERED_PRICE,
        currency="USD",
        price_unit="USD/mt",
        tiered_rule=TieredPriceRule(tiers, "mt", "USD", "USD/mt", mode=TierPricingMode.ALL_IN_VOLUME),
    )
    assert evaluate_pricing_convention(allin_conv, quantity=Decimal("200")).price == Decimal("40")

    # 9. Cost-plus price
    cp_conv = PricingConvention(
        "P-CP",
        "1",
        PricingMethod.COST_PLUS_PRICE,
        currency="USD",
        price_unit="USD/mt",
        cost_plus_rule=CostPlusRule(
            margin=Decimal("0.10"),
            currency="USD",
            price_unit="USD/mt",
            margin_mode=CostPlusMarginMode.PERCENTAGE_MARKUP,
        ),
    )
    validate_pricing_convention(cp_conv)
    assert evaluate_pricing_convention(
        cp_conv,
        cost_components=[CostComponent("feedstock", Decimal("180")), CostComponent("processing", Decimal("20"))],
    ).price == Decimal("220.00")

    # 10. Provisional price
    prov_conv = PricingConvention(
        "P-PROV",
        "1",
        PricingMethod.PROVISIONAL_PRICE,
        currency="USD",
        price_unit="USD/dmt",
        provisional_rule=ProvisionalPricingRule(
            provisional_basis="shipment_month_spot",
            finalisation_trigger="final_qp_and_assay",
            provisional_factor=Decimal("0.90"),
        ),
    )
    validate_pricing_convention(prov_conv)
    prov_res = evaluate_pricing_convention(prov_conv, estimated_price=Decimal("2000"))
    assert prov_res.is_provisional is True
    assert prov_res.price == Decimal("1800.00")

    # 11-13. Capped, Floored, Collared prices
    collar_conv = PricingConvention(
        "P-COLLAR",
        "1",
        PricingMethod.COLLARED_PRICE,
        currency="USD",
        price_unit="USD/bbl",
        limit_rule=PriceLimitRule(PriceLimitKind.COLLAR, floor=Decimal("60"), cap=Decimal("90")),
    )
    validate_pricing_convention(collar_conv)
    r_hi = evaluate_pricing_convention(collar_conv, base_price=Decimal("105"))
    assert r_hi.price == Decimal("90") and r_hi.was_capped is True and r_hi.was_floored is False
    r_lo = evaluate_pricing_convention(collar_conv, base_price=Decimal("45"))
    assert r_lo.price == Decimal("60") and r_lo.was_floored is True and r_lo.was_capped is False

    # 14. Custom price
    custom_conv = PricingConvention(
        "P-CUSTOM",
        "1",
        PricingMethod.CUSTOM_PRICE,
        currency="USD",
        price_unit="USD/mt",
        custom_rule=CustomPriceRule(
            calculator=lambda inp: Decimal(inp["base"]) * Decimal("2"),
            currency="USD",
            price_unit="USD/mt",
        ),
    )
    validate_pricing_convention(custom_conv)
    assert evaluate_pricing_convention(custom_conv, custom_inputs={"base": Decimal("33")}).price == Decimal("66")


def test_pricing_fallback_and_validation_errors():
    fb_sub = PricingFallbackRule(
        action=PricingFallbackAction.SUBSTITUTE_BENCHMARK,
        substitute_benchmark_id="BRENT-ALT",
        spread_adjustment=Decimal("-1.25"),
        reason="Primary benchmark unavailable",
    )
    res = apply_pricing_fallback(fb_sub, substitute_price=Decimal("78.00"))
    assert res.price == Decimal("76.75")
    assert res.used_fallback is True
    assert res.source_benchmark_id == "BRENT-ALT"

    fb_cf = PricingFallbackRule(action=PricingFallbackAction.CARRY_FORWARD, max_carry_forward_days=2)
    with pytest.raises(ValueError, match="exceeds max_carry_forward_days"):
        apply_pricing_fallback(fb_cf, prior_price=Decimal("70"), days_since_prior=5)

    # Validation catches missing required sub-rules and currency mismatch
    bad_lag = PricingConvention(
        "BAD-LAG",
        "1",
        PricingMethod.LAGGED_INDEX_PRICE,
        currency="USD",
        price_unit="USD/bbl",
        floating_rule=FloatingPriceRule("WTI", "USD", "USD/bbl", lag_periods=0),
    )
    with pytest.raises(PricingValidationError, match="lag_periods > 0"):
        validate_pricing_convention(bad_lag)

    bad_ccy = PricingConvention(
        "BAD-CCY",
        "1",
        PricingMethod.FIXED_PRICE,
        currency="USD",
        price_unit="USD/bbl",
        fixed_rule=FixedPriceRule(Decimal("70"), "EUR", "EUR/bbl"),
    )
    with pytest.raises(PricingValidationError, match="currency"):
        validate_pricing_convention(bad_ccy)


def test_pricing_package_all_exports_resolvable():
    for name in pricing.__all__:
        assert hasattr(pricing, name)
