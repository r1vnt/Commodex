from decimal import Decimal

import pytest

from commodex.core.conventions import RoundingMode, quotation
from commodex.core.conventions.quotation import (
    NegativePricePolicy,
    PriceBounds,
    PriceDirection,
    PriceDirectionRule,
    PriceScale,
    QuotationFormat,
    QuotationFormatStyle,
    QuotationPreset,
    QuotationRoundingRule,
    QuotationValidationError,
    SpreadQuotationMode,
    SpreadType,
    TickSizeRule,
    TickSizeTier,
    allows_negative_prices,
    convert_quote_price_with_units,
    default_quotation_convention,
    default_spread_convention,
    derive_tick_value,
    parse_fractional_quote,
    round_quote_price,
    validate_quotation_convention,
    validate_quoted_price,
    validate_spread_convention,
)


def test_all_fourteen_quotation_presets_validate_with_core_units():
    expected = (
        "USD_PER_BBL",
        "USD_PER_MMBTU",
        "EUR_PER_MWH",
        "GBP_PENCE_PER_THERM",
        "US_CENTS_PER_BUSHEL",
        "USD_PER_TONNE",
        "USD_PER_TROY_OUNCE",
        "USD_PER_DAY",
        "USD_PER_LOT",
        "EUR_PER_MW_PER_MONTH",
        "USD_PER_MMBTU_PREMIUM",
        "INDEX_POINTS",
        "PERCENTAGE_OF_BENCHMARK",
        "BASIS_POINTS",
    )
    assert tuple(p.name for p in QuotationPreset) == expected
    for preset in QuotationPreset:
        conv = default_quotation_convention(preset)
        validate_quotation_convention(conv, verify_pint_unit=True)
        assert conv.quotation_label


def test_us_cents_per_bushel_vs_usd_per_bushel_via_units():
    # Critical domain example: distinguishing US cents/bushel from USD/bushel
    cents_conv = default_quotation_convention(
        QuotationPreset.US_CENTS_PER_BUSHEL, contract_size=5000
    )
    usd_bu_scale = PriceScale.major("USD", scale_label="USD/bushel", pint_unit="USD/bushel")

    assert cents_conv.quotation_currency == "USc"
    assert cents_conv.major_currency == "USD"
    assert cents_conv.price_scale.is_minor_unit is True
    assert usd_bu_scale.is_minor_unit is False

    # 450.25 US cents/bushel -> 4.5025 USD/bushel (delegated to commodex.core.units)
    assert cents_conv.to_major_currency(Decimal("450.25")) == Decimal("4.5025")
    assert cents_conv.from_major_currency(Decimal("4.5025")) == Decimal("450.25")
    assert convert_quote_price_with_units(
        Decimal("450.25"), cents_conv.price_scale, usd_bu_scale
    ) == Decimal("4.5025")

    # CBOT Corn tick value: 0.25 USc/bu * 0.01 USD/USc * 5000 bu = $12.50
    assert cents_conv.tick_value() == Decimal("12.5000")

    # GBp/therm -> GBP/therm via core.units
    uk_gas = default_quotation_convention(
        QuotationPreset.GBP_PENCE_PER_THERM, contract_size=1000
    )
    assert uk_gas.to_major_currency(Decimal("85.50")) == Decimal("0.8550")
    assert uk_gas.tick_value() == Decimal("0.1000")


def test_tick_size_tiers_rounding_direction_bounds_and_formatting():
    # Tiered tick schedule
    tiered = TickSizeRule(
        tick_size=Decimal("0.01"),
        tiers=(
            TickSizeTier(Decimal("0.005"), min_price=Decimal("0"), max_price=Decimal("10")),
            TickSizeTier(Decimal("0.05"), min_price=Decimal("100")),
        ),
    )
    assert tiered.increment_for(Decimal("5")) == Decimal("0.005")
    assert tiered.increment_for(Decimal("50")) == Decimal("0.01")
    assert tiered.increment_for(Decimal("120")) == Decimal("0.05")
    assert tiered.is_valid_tick(Decimal("5.005")) is True
    assert tiered.is_valid_tick(Decimal("120.01")) is False
    assert derive_tick_value(Decimal("0.01"), 1000) == Decimal("10.00")

    # Rounding
    rr = QuotationRoundingRule(RoundingMode.HALF_UP, tick_size=Decimal("0.25"), display_precision=2)
    assert round_quote_price(Decimal("450.13"), rr) == Decimal("450.25")

    # Price direction
    std = PriceDirectionRule(PriceDirection.STANDARD)
    inv = PriceDirectionRule(PriceDirection.INVERSE)
    prem = PriceDirectionRule(PriceDirection.PREMIUM_DISCOUNT)
    assert std.economic_move_sign(Decimal("70"), Decimal("75")) == 1
    assert inv.economic_move_sign(Decimal("70"), Decimal("75")) == -1
    assert prem.classify_differential(Decimal("0.25")) == "premium"
    assert prem.classify_differential(Decimal("-0.10")) == "discount"
    assert prem.classify_differential(Decimal("0")) == "flat"

    # Negative price bounds (EPEX power bounded negative floor)
    epex_bounds = PriceBounds(
        NegativePricePolicy.BOUNDED, min_price=Decimal("-500"), max_price=Decimal("4000")
    )
    assert allows_negative_prices(epex_bounds) is True
    eur_mwh = default_quotation_convention(QuotationPreset.EUR_PER_MWH)
    validate_quoted_price(Decimal("-35.50"), eur_mwh)

    corn = default_quotation_convention(QuotationPreset.US_CENTS_PER_BUSHEL)
    with pytest.raises(QuotationValidationError, match="bounds"):
        validate_quoted_price(Decimal("-1.00"), corn)
    with pytest.raises(QuotationValidationError, match="tick"):
        validate_quoted_price(Decimal("450.10"), corn)

    # Fractional grain formatting & parsing (CBOT eighths)
    grain_fmt = QuotationFormat(
        display_precision=2,
        style=QuotationFormatStyle.FRACTIONAL_EIGHTHS,
        unit_suffix="USc/bu",
    )
    assert grain_fmt.format_quote(Decimal("450.25")) == "450'2 USc/bu"
    assert parse_fractional_quote("450'2", denominator=8) == Decimal("450.25")

    # Percentage & basis points formatting
    pct = default_quotation_convention(QuotationPreset.PERCENTAGE_OF_BENCHMARK)
    bps = default_quotation_convention(QuotationPreset.BASIS_POINTS)
    assert pct.format_price(Decimal("96.5")) == "96.50%"
    assert bps.format_price(Decimal("12.5")) == "+12.5 bps"


def test_all_eleven_spread_quotation_conventions():
    expected = (
        "CALENDAR_SPREAD",
        "LOCATION_SPREAD",
        "QUALITY_SPREAD",
        "BASIS_SPREAD",
        "CRACK_SPREAD",
        "SPARK_SPREAD",
        "DARK_SPREAD",
        "CLEAN_SPARK_SPREAD",
        "CLEAN_DARK_SPREAD",
        "CRUSH_SPREAD",
        "RATIO_SPREAD",
    )
    assert tuple(s.name for s in SpreadType) == expected

    for st in SpreadType:
        spread = default_spread_convention(st)
        validate_spread_convention(spread)
        assert spread.spread_type is st
        assert len(spread.long_legs) >= 1
        assert len(spread.short_legs) >= 1

    # Verify canonical 3:2:1 crack spread ratios & 42 gal/bbl unit relationships
    crack = default_spread_convention(SpreadType.CRACK_SPREAD)
    assert crack.leg_ratio_summary == (
        ("gasoline", 1, Decimal("2")),
        ("distillate", 1, Decimal("1")),
        ("crude_oil", -1, Decimal("3")),
    )
    assert all(rel.default_factor == Decimal("42") for rel in crack.unit_relationships)

    # Clean spark spread includes electricity (+1), gas (-1), and carbon emissions (-1)
    clean_spark = default_spread_convention(SpreadType.CLEAN_SPARK_SPREAD)
    assert [leg.leg_id for leg in clean_spark.legs] == [
        "electricity",
        "natural_gas",
        "carbon_emissions",
    ]
    assert [leg.sign for leg in clean_spark.legs] == [1, -1, -1]

    # Ratio spread uses RATIO mode and disallows negative by default
    ratio = default_spread_convention(SpreadType.RATIO_SPREAD)
    assert ratio.quotation_mode is SpreadQuotationMode.RATIO
    assert ratio.allows_negative is False


def test_quotation_package_all_exports_resolvable():
    for name in quotation.__all__:
        assert hasattr(quotation, name)
