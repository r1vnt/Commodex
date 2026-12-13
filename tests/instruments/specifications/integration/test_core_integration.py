"""Core Units, Calendar, and Conventions integration tests (Section 23) + layering guard."""

from __future__ import annotations

import ast
from datetime import UTC, date, datetime, time
from decimal import Decimal
from pathlib import Path

from commodex.core.calendar.enums import CalendarType
from commodex.core.calendar.types import (
    CalendarDefinition,
    CalendarProvenance,
    HolidayRule,
    SessionTemplate,
    WeekMask,
    YearMonth,
)
from commodex.core.conventions.enums import RoundingMode
from commodex.core.conventions.payment import business_days_lag
from commodex.core.conventions.pricing import (
    FixedPriceRule,
    PricingContext,
    PricingConvention,
    PricingFallbackAction,
    PricingFallbackRule,
    PricingMethod,
)
from commodex.core.conventions.quality import (
    QualityAdjustmentMode,
    QualityAdjustmentRule,
    QualityPenaltyRule,
)
from commodex.instruments.specifications.base import ProductSpecification
from commodex.instruments.specifications.enums import InstrumentType, MarketType
from commodex.instruments.specifications.integration import (
    calculate_gas_delivery_quantity,
    calculate_power_delivery_exposure,
    calculate_specification_tick_value,
    convert_agricultural_bushels,
    convert_gas_volume_to_energy,
    convert_oil_mass_volume,
    convert_precious_metal_quantity,
    convert_specification_quantity,
    convert_specification_settlement_currency,
    evaluate_specification_fallback,
    evaluate_specification_grade_adjustment,
    evaluate_specification_linear_settlement,
    evaluate_specification_price,
    generate_listing_months,
    parse_price_quotation_unit,
    parse_quality_measurement,
    quantize_monetary_amount,
    resolve_benchmark_fixing_dates,
    resolve_contract_month_code,
    resolve_historical_listing,
    resolve_specification_delivery_period,
    resolve_specification_expiry_date,
    resolve_specification_payment_date,
    round_specification_price_to_tick,
)
from commodex.instruments.specifications.pricing import (
    PricingPeriodAnchor,
    PricingPeriodSpecification,
)
from commodex.instruments.specifications.registry import SpecificationRegistry
from commodex.core.conventions.types import EffectivePeriod


def _exchange_cal() -> CalendarDefinition:
    return CalendarDefinition(
        calendar_id="INT_EXCHANGE",
        name="Integration Exchange Calendar",
        calendar_type=CalendarType.EXCHANGE,
        timezone="UTC",
        weekmask=WeekMask.MON_FRI,
        holiday_rules=(HolidayRule(name="Test Holiday", month=5, day=3),),
        session_templates=(
            SessionTemplate(name="reg", open_local=time(8, 0), close_local=time(17, 0), applicable_weekdays=WeekMask.MON_FRI),
        ),
        overrides=(),
        valid_from=date(2020, 1, 1),
        valid_to=date(2030, 12, 31),
        version="1.0.0",
        provenance=CalendarProvenance(source="integration-test"),
    )


def test_section_23_1_units_integration() -> None:
    # 1. Price quotation parsing
    assert parse_price_quotation_unit("USD/bbl") == ("USD", "bbl")
    # 2. Tick value dimensional multiplication
    assert calculate_specification_tick_value(Decimal("0.01"), Decimal("1000"), currency="USD").tick_value == Decimal("10.00")
    # 3. Contract size quantity conversions
    assert convert_specification_quantity(Decimal("25"), "tonne", "kg") == Decimal("25000")
    # 4. Gas energy basis (volume to energy)
    energy = convert_gas_volume_to_energy(Decimal("1000"), "scf", "MMBtu", btu_per_scf=1030.0)
    assert energy > Decimal("1.0")
    # 5. Oil mass/volume basis (API gravity / bbl_per_mt)
    tonnes = convert_oil_mass_volume(Decimal("733"), "bbl", "tonne", bbl_per_mt=7.33)
    assert abs(tonnes - Decimal("100")) < Decimal("0.01")
    # 6. Precious metal troy-ounce conversion
    grams = convert_precious_metal_quantity(Decimal("100"), "troy_ounce", "gram")
    assert abs(grams - Decimal("3110.34768")) < Decimal("0.01")
    # 7. Agricultural commodity-specific bushel conversion (corn vs wheat differ!)
    corn_mt = convert_agricultural_bushels(Decimal("5000"), "bushel", "tonne", product="corn")
    wheat_mt = convert_agricultural_bushels(Decimal("5000"), "bushel", "tonne", product="wheat")
    assert wheat_mt > corn_mt > Decimal("120")
    # 8. Quality measurements (percent, ppm)
    sulphur = parse_quality_measurement(Decimal("0.42"), "percent")
    assert sulphur.magnitude == Decimal("0.42")
    # 9. Settlement currency FX conversion
    fx = convert_specification_settlement_currency(
        Decimal("1000"), "USD", "EUR", fx_rates={("USD", "EUR"): Decimal("0.92")}, fx_reference="ECB"
    )
    assert fx.target_amount == Decimal("920.00")
    # 10. Monetary precision quantization
    assert quantize_monetary_amount(Decimal("12.345"), decimals=2, rounding_mode=RoundingMode.HALF_UP) == Decimal("12.35")


def test_section_23_2_calendar_integration() -> None:
    cal = _exchange_cal()
    # 1. Listing cycle contract generation
    months = generate_listing_months(2027, 1, count=4, eligible_months=(3, 6, 9, 12))
    assert months == (YearMonth(2027, 3), YearMonth(2027, 6), YearMonth(2027, 9), YearMonth(2027, 12))
    # 2. Contract month prompt-code resolution
    ym, code = resolve_contract_month_code("M", 2027)
    assert ym == YearMonth(2027, 6) and "M" in code
    # 3 & 4. Expiry & last trading date
    exp = resolve_specification_expiry_date(YearMonth(2027, 5), cal, business_days_before_month_start=2)
    assert exp == date(2027, 4, 29)
    # 5. Delivery period generation
    dr = resolve_specification_delivery_period("2027-04")
    assert dr.start == date(2027, 4, 1) and dr.end == date(2027, 5, 1)
    # 6. Power quantity actual delivery hours (DST spring-forward 23h)
    pwr = calculate_power_delivery_exposure(date(2027, 3, 28), date(2027, 3, 29), mw_rate=Decimal("5"), timezone="Europe/London")
    assert pwr.actual_hours == Decimal("23") and pwr.total_mwh == Decimal("115")
    # 7. Gas quantity gas-day counting
    g_days, g_qty = calculate_gas_delivery_quantity(date(2027, 4, 1), date(2027, 5, 1), daily_rate=Decimal("1000"))
    assert g_days == Decimal("30") and g_qty == Decimal("30000")
    # 8. Benchmark fixing assessment schedule
    fixed_period = resolve_benchmark_fixing_dates(
        PricingPeriodSpecification(anchor=PricingPeriodAnchor.CONTRACT_MONTH, calendar_id="INT_EXCHANGE"),
        date(2027, 5, 1),
        cal,
    )
    assert date(2027, 5, 3) not in fixed_period.observation_dates  # holiday excluded
    # 9. Payment date via settlement calendar (distinct from exchange trading calendar)
    settle_cal = CalendarDefinition(
        calendar_id="INT_SETTLEMENT",
        name="Integration Settlement Calendar",
        calendar_type=CalendarType.SETTLEMENT,
        timezone="UTC",
        weekmask=WeekMask.MON_FRI,
        holiday_rules=(HolidayRule(name="Test Holiday", month=5, day=3),),
        session_templates=(
            SessionTemplate(name="settle", open_local=time(8, 0), close_local=time(17, 0), applicable_weekdays=WeekMask.MON_FRI),
        ),
        overrides=(),
        valid_from=date(2020, 1, 1),
        valid_to=date(2030, 12, 31),
        version="1.0.0",
        provenance=CalendarProvenance(source="integration-test"),
    )
    pay_dt = resolve_specification_payment_date(date(2027, 4, 30), lag_rule=business_days_lag(2), payment_calendar=settle_cal)
    assert pay_dt == date(2027, 5, 5)  # skips weekend + May 3 holiday
    # 10. Historical listing effective-dated resolution
    reg = SpecificationRegistry()
    reg.register(
        ProductSpecification(
            specification_id="HIST.LIST.1",
            version="1.0.0",
            product_id="HL",
            commodity_id="CRUDE_OIL",
            instrument_type=InstrumentType.FUTURE,
            name="Historical Listing V1",
            market_type=MarketType.EXCHANGE,
            quotation={"currency": "USD", "unit": "bbl"},
            quantity={"lot_size": 1000, "unit": "bbl"},
            lifecycle={"expiry": "monthly"},
            settlement={"settlement_type": "cash"},
            effective_period=EffectivePeriod(start=date(2026, 1, 1), end=date(2027, 1, 1)),
        )
    )
    assert resolve_historical_listing(reg, "HIST.LIST.1", effective_date=date(2026, 6, 1)).version == "1.0.0"


def test_section_23_3_conventions_integration_and_layering_guard() -> None:
    # 1. Tick rounding
    assert round_specification_price_to_tick(Decimal("75.256"), Decimal("0.01")) == Decimal("75.26")
    # 3. Settlement obligation calculation
    cash_amount = evaluate_specification_linear_settlement(
        quantity=Decimal("1000"),
        contract_price=Decimal("70"),
        settlement_price=Decimal("75"),
        direction=1,
    )
    assert cash_amount == Decimal("5000")
    # 5. Grade adjustment premium/penalty
    adj_rule = QualityAdjustmentRule(
        mode=QualityAdjustmentMode.ADDITIVE_PENALTY,
        penalty_rule=QualityPenaltyRule(
            threshold=Decimal("0.50"),
            rate_per_step=Decimal("0.50"),
            step_size=Decimal("0.10"),
            penalise_above=True,
        ),
    )
    adj_res = evaluate_specification_grade_adjustment(adj_rule, Decimal("0.70"))
    assert adj_res.value == Decimal("-1.00")
    # 6. Pricing basis determination
    p_conv = PricingConvention(
        convention_id="CUSTOM.FIXED.P",
        version="1.0.0",
        method=PricingMethod.FIXED_PRICE,
        currency="USD",
        price_unit="USD/bbl",
        fixed_rule=FixedPriceRule(price=Decimal("75"), currency="USD", price_unit="USD/bbl"),
    )
    assert evaluate_specification_price(p_conv, PricingContext(pricing_date=date(2027, 4, 1))).price == Decimal("75")
    # 10. Reference fallback substitution
    fb_rule = PricingFallbackRule(
        action=PricingFallbackAction.SUBSTITUTE_BENCHMARK,
        substitute_benchmark_id="BACKUP.BMK",
    )
    fb_res = evaluate_specification_fallback(fb_rule, substitute_prices={"BACKUP.BMK": Decimal("74.50")})
    assert fb_res.price == Decimal("74.50")

    # Strict upward-only layering check: core/{units,calendar,conventions} NEVER import commodex.instruments
    core_root = Path(__file__).resolve().parents[4] / "src" / "commodex" / "core"
    for py_file in core_root.rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert "instruments" not in alias.name, f"Layering violation in {py_file}: {alias.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert "instruments" not in node.module, f"Layering violation in {py_file}: {node.module}"
