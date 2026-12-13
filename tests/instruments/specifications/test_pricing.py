"""Unit tests for commodex.instruments.specifications.pricing (Sections 13.1–13.3)."""

from __future__ import annotations

from datetime import date, time
from decimal import Decimal

import pytest

from commodex.core.calendar.enums import CalendarType
from commodex.core.calendar.types import (
    CalendarDefinition,
    CalendarProvenance,
    DateRange,
    HolidayRule,
    SessionTemplate,
    WeekMask,
)
from commodex.instruments.specifications.pricing import (
    AveragePriceSpecification,
    AveragingMethod,
    CustomPriceSpecification,
    DifferentialCategory,
    DifferentialComponentSpecification,
    DifferentialMode,
    DifferentialPriceSpecification,
    DisruptionTrigger,
    EscalationMechanism,
    EscalationSpecification,
    EscalationStep,
    FallbackStepSpecification,
    FixedPriceSpecification,
    FloatingPriceSpecification,
    FormulaInputSpecification,
    FormulaPriceSpecification,
    IndexLinkedPriceSpecification,
    ObservationSelection,
    PriceCapSpecification,
    PriceCollarSpecification,
    PriceFloorSpecification,
    PriceLimitKind,
    PriceOptionalitySpecification,
    PricingFallbackAction,
    PricingFallbackSpecification,
    PricingMethod,
    PricingPeriodAnchor,
    PricingPeriodSpecification,
    PricingSpecification,
    PricingSpecificationScope,
    ProvisionalPriceSpecification,
    QuantityTierTerm,
    TierPricingMode,
    TieredPriceSpecification,
    WeightBasis,
    WindowBoundStyle,
    WindowOffsetUnit,
)


def _sample_calendar(calendar_id: str = "TEST_ENERGY") -> CalendarDefinition:
    return CalendarDefinition(
        calendar_id=calendar_id,
        name="Test Energy Calendar",
        calendar_type=CalendarType.EXCHANGE,
        timezone="UTC",
        weekmask=WeekMask.MON_FRI,
        holiday_rules=(
            HolidayRule(name="April 2 Holiday", month=4, day=2),
            HolidayRule(name="April 15 Holiday", month=4, day=15),
        ),
        session_templates=(
            SessionTemplate(
                name="regular",
                open_local=time(8, 0),
                close_local=time(18, 0),
                applicable_weekdays=WeekMask.MON_FRI,
            ),
        ),
        overrides=(),
        valid_from=date(2020, 1, 1),
        valid_to=date(2030, 12, 31),
        version="1.0.0",
        provenance=CalendarProvenance(source="pricing-spec-test"),
    )


def test_product_vs_trade_fixed_price_and_validation() -> None:
    # Reusable product template declares currency & unit without hardcoding USD 75/bbl
    product_fixed = FixedPriceSpecification(
        currency="usd",
        quotation_unit="bbl",
        scope=PricingSpecificationScope.PRODUCT,
    )
    product_spec = PricingSpecification(
        pricing_method=PricingMethod.FIXED_PRICE,
        currency="USD",
        quotation_unit="bbl",
        scope=PricingSpecificationScope.PRODUCT,
        fixed=product_fixed,
    )
    assert product_spec.fixed is not None
    assert product_spec.fixed.amount is None
    assert product_spec.fixed.currency == "USD"

    # Reject trade-specific amount embedded directly in a reusable product specification
    with pytest.raises(ValueError, match="cannot hardcode a trade-specific amount"):
        FixedPriceSpecification(
            currency="USD",
            quotation_unit="bbl",
            amount=Decimal("75"),
            scope=PricingSpecificationScope.PRODUCT,
        )

    # Bind trade-level fixed price of USD 75/bbl cleanly
    trade_fixed = product_fixed.bind_trade_price(Decimal("75"))
    trade_spec = PricingSpecification(
        pricing_method=PricingMethod.FIXED_PRICE,
        currency="USD",
        quotation_unit="bbl",
        scope=PricingSpecificationScope.TRADE,
        fixed=trade_fixed,
    )
    assert trade_spec.fixed is not None
    assert trade_spec.fixed.amount == Decimal("75")

    # Reject trade-level fixed price without amount or using binary float
    with pytest.raises(ValueError, match="requires an explicit amount"):
        FixedPriceSpecification(currency="USD", quotation_unit="bbl", scope=PricingSpecificationScope.TRADE)
    with pytest.raises(TypeError, match="exact Decimal"):
        product_fixed.bind_trade_price(75.25)  # type: ignore[arg-type]


def test_all_pricing_mechanisms_and_introspection() -> None:
    period = PricingPeriodSpecification(
        anchor=PricingPeriodAnchor.DELIVERY_PERIOD,
        bound_style=WindowBoundStyle.FULL_PERIOD,
        calendar_id="TEST_ENERGY",
    )
    fallback = PricingFallbackSpecification(
        steps=(
            FallbackStepSpecification(action=PricingFallbackAction.CARRY_FORWARD, max_carry_forward_days=3),
            FallbackStepSpecification(
                action=PricingFallbackAction.SUBSTITUTE_BENCHMARK,
                substitute_benchmark_id="BACKUP.BRENT",
            ),
        ),
        triggers=(DisruptionTrigger.MISSING_FIXING, DisruptionTrigger.BENCHMARK_DISCONTINUED),
        fallback_calendar_id="TEST_ENERGY",
    )

    # Floating
    flt = PricingSpecification(
        pricing_method=PricingMethod.FLOATING_PRICE,
        currency="USD",
        quotation_unit="bbl",
        floating=FloatingPriceSpecification(
            benchmark_id="DATED_BRENT",
            fixing_period=period,
            observation_selection=ObservationSelection.SETTLEMENT,
            publication_calendar_id="PUB_CAL",
        ),
        fallback=fallback,
    )
    assert flt.referenced_benchmarks == ("DATED_BRENT", "BACKUP.BRENT")
    assert flt.referenced_calendars == ("TEST_ENERGY", "PUB_CAL")

    # Average
    avg = PricingSpecification(
        pricing_method=PricingMethod.AVERAGE_PRICE,
        currency="USD",
        quotation_unit="MMBtu",
        average=AveragePriceSpecification(
            benchmark_id="HENRY_HUB",
            observation_schedule=period,
            averaging_method=AveragingMethod.QUANTITY_WEIGHTED_MEAN,
            weight_basis=WeightBasis.DELIVERY_QUANTITY,
        ),
    )
    assert avg.average is not None and avg.average.weight_basis is WeightBasis.DELIVERY_QUANTITY

    # Geometric mean rejects allow_negative_prices=True
    with pytest.raises(ValueError, match="Geometric mean"):
        AveragePriceSpecification(
            benchmark_id="HENRY_HUB",
            observation_schedule=period,
            averaging_method=AveragingMethod.GEOMETRIC_MEAN,
            allow_negative_prices=True,
        )

    # Differential
    diff = PricingSpecification(
        pricing_method=PricingMethod.BENCHMARK_PLUS_DIFFERENTIAL,
        currency="USD",
        quotation_unit="bbl",
        differential=DifferentialPriceSpecification(
            benchmark_id="DATED_BRENT",
            adjustments=(
                DifferentialComponentSpecification(
                    name="grade_sulphur",
                    category=DifferentialCategory.QUALITY,
                    mode=DifferentialMode.ADDITIVE,
                    value=Decimal("-1.25"),
                    currency="USD",
                    unit="bbl",
                ),
            ),
            pricing_period=period,
        ),
    )
    assert diff.referenced_benchmarks == ("DATED_BRENT",)

    # Formula
    form = PricingSpecification(
        pricing_method=PricingMethod.FORMULA_PRICE,
        currency="USD",
        quotation_unit="MMBtu",
        formula=FormulaPriceSpecification(
            formula_id="LNG_JCC_SLOPE_V1",
            required_inputs=(
                FormulaInputSpecification(input_name="jcc", reference_id="JCC_CRUDE", weight=Decimal("0.145")),
            ),
            constant_offset=Decimal("0.50"),
        ),
    )
    assert form.referenced_benchmarks == ("JCC_CRUDE",)

    # Index-linked & lagged index
    idx = PricingSpecification(
        pricing_method=PricingMethod.LAGGED_INDEX_PRICE,
        currency="EUR",
        quotation_unit="MWh",
        index_linked=IndexLinkedPriceSpecification(
            index_id="TTF_MONTH_AHEAD",
            multiplier=Decimal("1.05"),
            lag_periods=1,
            lag_unit=WindowOffsetUnit.MONTHS,
        ),
    )
    assert idx.index_linked is not None and idx.index_linked.is_lagged is True

    # Tiered
    tiered = PricingSpecification(
        pricing_method=PricingMethod.TIERED_PRICE,
        currency="USD",
        quotation_unit="tonne",
        tiered=TieredPriceSpecification(
            quantity_unit="tonne",
            mode=TierPricingMode.MARGINAL,
            tiers=(
                QuantityTierTerm(min_quantity=Decimal("0"), max_quantity=Decimal("10000"), unit_price=Decimal("820")),
                QuantityTierTerm(min_quantity=Decimal("10000"), max_quantity=None, unit_price=Decimal("795")),
            ),
        ),
    )
    assert tiered.tiered is not None and len(tiered.tiered.tiers) == 2

    # Escalating
    esc = PricingSpecification(
        pricing_method=PricingMethod.ESCALATING_PRICE,
        currency="USD",
        quotation_unit="tonne",
        escalation=EscalationSpecification(
            mechanism=EscalationMechanism.INDEX_RATIO,
            reference_index_id="US_CPI_U",
            base_index_level=Decimal("300"),
            rate_floor=Decimal("0"),
            rate_cap=Decimal("0.05"),
        ),
    )
    assert esc.referenced_benchmarks == ("US_CPI_U",)
    stepped = EscalationSpecification(
        mechanism=EscalationMechanism.STEPPED_SCHEDULE,
        steps=(EscalationStep(effective_date=date(2027, 1, 1), price=Decimal("50")),),
    )
    assert len(stepped.steps) == 1

    # Provisional
    prov = PricingSpecification(
        pricing_method=PricingMethod.PROVISIONAL_PRICE,
        currency="USD",
        quotation_unit="tonne",
        provisional=ProvisionalPriceSpecification(
            preliminary_reference_id="LME_CU_CASH_PROVISIONAL",
            final_reference_id="LME_CU_CASH_M_PLUS_3",
            preliminary_pricing_period=period,
            final_pricing_period=PricingPeriodSpecification(
                anchor=PricingPeriodAnchor.SHIPMENT_PERIOD,
                bound_style=WindowBoundStyle.LAGGED_PERIOD,
                lag_periods=3,
                offset_unit=WindowOffsetUnit.MONTHS,
                calendar_id="LME_CAL",
            ),
            provisional_percentage=Decimal("0.90"),
            true_up_lag_value=5,
            requires_final_assay=True,
        ),
    )
    assert prov.referenced_benchmarks == ("LME_CU_CASH_PROVISIONAL", "LME_CU_CASH_M_PLUS_3")
    assert prov.referenced_calendars == ("TEST_ENERGY", "LME_CAL")

    # Capped, floored, collared
    cap = PricingSpecification(
        pricing_method=PricingMethod.CAPPED_PRICE,
        currency="USD",
        quotation_unit="bbl",
        optionality=PriceOptionalitySpecification(
            kind=PriceLimitKind.CAP,
            cap=PriceCapSpecification(cap_price=Decimal("95"), currency="USD", quotation_unit="bbl"),
        ),
    )
    flr = PricingSpecification(
        pricing_method=PricingMethod.FLOORED_PRICE,
        currency="USD",
        quotation_unit="bbl",
        optionality=PriceOptionalitySpecification(
            kind=PriceLimitKind.FLOOR,
            floor=PriceFloorSpecification(floor_price=Decimal("60"), currency="USD", quotation_unit="bbl"),
        ),
    )
    col = PricingSpecification(
        pricing_method=PricingMethod.COLLARED_PRICE,
        currency="USD",
        quotation_unit="bbl",
        optionality=PriceOptionalitySpecification(
            kind=PriceLimitKind.COLLAR,
            collar=PriceCollarSpecification(
                floor=PriceFloorSpecification(floor_price=Decimal("60"), currency="USD", quotation_unit="bbl"),
                cap=PriceCapSpecification(cap_price=Decimal("95"), currency="USD", quotation_unit="bbl"),
            ),
        ),
    )
    assert cap.optionality is not None and flr.optionality is not None and col.optionality is not None

    # Custom
    cust = PricingSpecification(
        pricing_method=PricingMethod.CUSTOM_PRICE,
        currency="USD",
        quotation_unit="bbl",
        custom=CustomPriceSpecification(
            convention_id="DESK.CUSTOM.FORMULA.1",
            required_references=("WTI_CUSHING", "WCS_HARDISTY"),
        ),
    )
    assert cust.referenced_benchmarks == ("WTI_CUSHING", "WCS_HARDISTY")

    # Validation checks: inverted collar, overlapping tiers, mismatched currency, missing component
    with pytest.raises(ValueError, match="floor_price cannot exceed cap_price"):
        PriceCollarSpecification(
            floor=PriceFloorSpecification(floor_price=Decimal("100")),
            cap=PriceCapSpecification(cap_price=Decimal("90")),
        )
    with pytest.raises(ValueError, match="cannot overlap"):
        TieredPriceSpecification(
            quantity_unit="tonne",
            tiers=(
                QuantityTierTerm(min_quantity=Decimal("0"), max_quantity=Decimal("100"), unit_price=Decimal("10")),
                QuantityTierTerm(min_quantity=Decimal("50"), max_quantity=Decimal("200"), unit_price=Decimal("9")),
            ),
        )
    with pytest.raises(ValueError, match="requires 'floating'"):
        PricingSpecification(pricing_method=PricingMethod.FLOATING_PRICE)
    with pytest.raises(ValueError, match="conflicts with PricingSpecification currency"):
        PricingSpecification(
            pricing_method=PricingMethod.FLOATING_PRICE,
            currency="USD",
            floating=FloatingPriceSpecification(benchmark_id="TTF", fixing_period=period, currency="EUR"),
        )


def test_pricing_period_anchors_and_calendar_delegation() -> None:
    # All 11 required anchors from Section 13.3 exist
    required_anchors = {
        "contract_month",
        "delivery_period",
        "shipment_period",
        "loading_date",
        "discharge_date",
        "bill_of_lading_date",
        "nomination_date",
        "trade_date",
        "invoice_date",
        "expiry_date",
        "benchmark_publication_date",
    }
    assert required_anchors.issubset({a.value for a in PricingPeriodAnchor})

    cal = _sample_calendar()

    # Full-period contract month delegates to Calendar and excludes holidays (2027-04-02, 2027-04-15)
    month_spec = PricingPeriodSpecification(
        anchor=PricingPeriodAnchor.CONTRACT_MONTH,
        bound_style=WindowBoundStyle.FULL_PERIOD,
        calendar_id="TEST_ENERGY",
    )
    res_month = month_spec.resolve_dates(date(2027, 4, 1), cal)
    assert res_month.period == DateRange(date(2027, 4, 1), date(2027, 5, 1))
    assert date(2027, 4, 2) not in res_month.observation_dates
    assert date(2027, 4, 15) not in res_month.observation_dates
    assert date(2027, 4, 1) in res_month.observation_dates

    # Event-anchored 2-1-2 around bill-of-lading date delegates business-day shifts to Calendar
    bl_spec = PricingPeriodSpecification(
        anchor=PricingPeriodAnchor.BILL_OF_LADING_DATE,
        bound_style=WindowBoundStyle.SYMMETRIC_AROUND_ANCHOR,
        offset_before=2,
        offset_after=2,
        offset_unit=WindowOffsetUnit.PRICING_DAYS,
        calendar_id="TEST_ENERGY",
    )
    # 2027-04-15 is a holiday; anchor on 2027-04-14 (Wed):
    # -2 bdays = Mon Apr 12, +2 bdays skips Thu Apr 15 holiday -> Fri Apr 16 (+1), Mon Apr 19 (+2)
    res_bl = bl_spec.resolve_dates(date(2027, 4, 14), cal)
    assert res_bl.observation_dates == (
        date(2027, 4, 12),
        date(2027, 4, 13),
        date(2027, 4, 14),
        date(2027, 4, 16),
        date(2027, 4, 19),
    )

    # Calendar mismatch rejected
    wrong_cal = _sample_calendar("OTHER_CAL")
    with pytest.raises(ValueError, match="does not match specification calendar_id"):
        bl_spec.resolve_dates(date(2027, 4, 14), wrong_cal)
