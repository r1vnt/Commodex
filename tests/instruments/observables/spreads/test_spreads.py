"""Tests for Section 11 commodity spread observables (`commodex.instruments.observables.spreads`)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import importlib

import pytest

from commodex.core.conventions.quotation.spreads import default_spread_convention
from commodex.instruments.observables.spreads import (
    SpreadAdjustment,
    SpreadCategory,
    SpreadLegObservation,
    SpreadOriginKind,
    SpreadQuotationMode,
    SpreadType,
    TimingSynchronisationPolicy,
    compare_observed_and_derived_spread,
    compute_price_ratio,
    create_observed_basis_spread,
    create_observed_calendar_spread,
    create_observed_clean_dark_spread,
    create_observed_clean_spark_spread,
    create_observed_crack_spread,
    create_observed_crush_spread,
    create_observed_dark_spread,
    create_observed_freight_spread,
    create_observed_intercommodity_spread,
    create_observed_location_spread,
    create_observed_processing_spread,
    create_observed_quality_spread,
    create_observed_spark_spread,
    derive_basis_spread,
    derive_calendar_spread,
    derive_clean_dark_spread,
    derive_clean_spark_spread,
    derive_crack_spread,
    derive_crush_spread,
    derive_dark_spread,
    derive_freight_spread,
    derive_intercommodity_spread,
    derive_location_spread,
    derive_processing_spread,
    derive_quality_spread,
    derive_simple_spread,
    derive_spark_spread,
    ensure_directly_observed_spread,
    ratio_summary_from_convention,
    validate_leg_synchronisation,
    validate_spread_observation,
)

SPREAD_MODULES = (
    "__init__",
    "types",
    "calendar",
    "location",
    "basis",
    "quality",
    "intercommodity",
    "crack",
    "spark",
    "dark",
    "clean_spark",
    "clean_dark",
    "crush",
    "freight",
    "processing",
    "observed",
    "derived",
    "ratios",
    "validation",
)


def test_all_nineteen_spread_modules_importable() -> None:
    for mod in SPREAD_MODULES:
        target = (
            "commodex.instruments.observables.spreads"
            if mod == "__init__"
            else f"commodex.instruments.observables.spreads.{mod}"
        )
        assert importlib.import_module(target) is not None


def test_observed_vs_derived_calendar_spread_and_timing_synchronisation() -> None:
    d = date(2027, 6, 1)
    t1 = datetime(2027, 6, 1, 14, 0, 0, tzinfo=timezone.utc)
    t2 = datetime(2027, 6, 1, 14, 0, 20, tzinfo=timezone.utc)
    t_late = datetime(2027, 6, 1, 14, 15, 0, tzinfo=timezone.utc)

    # Directly observed calendar spread on exchange
    obs_cal = create_observed_calendar_spread(
        "SPREAD.CAL.CRUDE.M1_M2",
        value=Decimal("0.85"),
        currency="USD",
        quotation_unit="bbl",
        reference_date=d,
        observed_at=t1,
        venue_id="EXCH_A",
    )
    assert obs_cal.is_directly_observed is True
    assert ensure_directly_observed_spread(obs_cal) is obs_cal

    # Derived calendar spread from two independently observed futures legs
    near = SpreadLegObservation(
        leg_id="near_period",
        observable_id="PRICE.FUTURE.CRUDE.M1",
        price=Decimal("78.50"),
        currency="USD",
        quotation_unit="bbl",
        reference_date=d,
        observed_at=t1,
        delivery_period="2027-07",
    )
    far = SpreadLegObservation(
        leg_id="far_period",
        observable_id="PRICE.FUTURE.CRUDE.M2",
        price=Decimal("77.60"),
        currency="USD",
        quotation_unit="bbl",
        reference_date=d,
        observed_at=t2,
        delivery_period="2027-08",
    )
    sync_ok = TimingSynchronisationPolicy(max_timing_mismatch=timedelta(seconds=30), require_timestamps=True)
    der_cal = derive_calendar_spread(near, far, spread_id="SPREAD.CAL.CRUDE.M1_M2.DERIVED", sync_policy=sync_ok)

    assert der_cal.is_derived is True
    assert der_cal.value == Decimal("0.90")
    assert der_cal.provenance is not None
    assert der_cal.provenance.timing_mismatch == timedelta(seconds=20)
    assert der_cal.provenance.convention_id == "SPREAD-CALENDAR_SPREAD"

    # Quantify difference between directly quoted spread (0.85) and leg-derived spread (0.90)
    assert compare_observed_and_derived_spread(obs_cal, der_cal) == Decimal("-0.05")

    # Derived spread cannot silently substitute for directly observed spread
    with pytest.raises(ValueError, match="cannot substitute"):
        ensure_directly_observed_spread(der_cal)
    assert validate_spread_observation(der_cal, require_directly_observed=True).is_valid is False

    # Excess timing mismatch is rejected during derivation and flagged by validation
    far_late = SpreadLegObservation(
        leg_id="far_period",
        observable_id="PRICE.FUTURE.CRUDE.M2",
        price=Decimal("77.60"),
        currency="USD",
        quotation_unit="bbl",
        reference_date=d,
        observed_at=t_late,
    )
    with pytest.raises(ValueError, match="timing mismatch"):
        derive_calendar_spread(near, far_late, spread_id="SPREAD.BAD_SYNC", sync_policy=sync_ok)

    unconstrained = derive_calendar_spread(near, far_late, spread_id="SPREAD.UNSYNC")
    sync_res = validate_leg_synchronisation(unconstrained, policy=sync_ok)
    assert sync_res.is_valid is False
    assert "EXCESSIVE_LEG_TIMING_MISMATCH" in sync_res.error_codes


def test_crack_spark_dark_clean_and_crush_spreads_with_core_conventions_units_and_fx() -> None:
    d = date(2027, 6, 1)
    t = datetime(2027, 6, 1, 16, 0, tzinfo=timezone.utc)

    # 1. 3:2:1 Crack spread using Core CRACK_SPREAD convention & 42 gal/bbl conversion
    # Gasoline = 2.50 USD/gal (= 105 USD/bbl), Distillate = 2.60 USD/gal (= 109.20 USD/bbl), Crude = 80 USD/bbl
    # (2*105 + 1*109.20 - 3*80) / 3 = (210 + 109.20 - 240) / 3 = 79.20 / 3 = 26.40 USD/bbl
    crack_conv = default_spread_convention(SpreadType.CRACK_SPREAD)
    assert len(ratio_summary_from_convention(crack_conv)) == 3

    crack = derive_crack_spread(
        spread_id="SPREAD.CRACK.321",
        crude_leg=SpreadLegObservation(
            leg_id="crude_oil", observable_id="PRICE.WTI", price=Decimal("80"), currency="USD", quotation_unit="bbl", reference_date=d, observed_at=t
        ),
        gasoline_leg=SpreadLegObservation(
            leg_id="gasoline", observable_id="PRICE.RBOB", price=Decimal("2.50"), currency="USD", quotation_unit="gal", reference_date=d, observed_at=t
        ),
        distillate_leg=SpreadLegObservation(
            leg_id="distillate", observable_id="PRICE.ULSD", price=Decimal("2.60"), currency="USD", quotation_unit="gal", reference_date=d, observed_at=t
        ),
    )
    assert crack.value == Decimal("26.40")
    assert crack.provenance is not None and crack.provenance.output_divisor == Decimal("3")

    # 2. Spark & Clean Spark spread (EUR/MWh)
    # Power = 95 EUR/MWh, Gas = 30 EUR/MWh, efficiency = 0.5 (heat_rate = 2.0), Carbon = 70 EUR/tCO2e, intensity = 0.4
    power = SpreadLegObservation(
        leg_id="electricity", observable_id="PRICE.POWER.DE", price=Decimal("95"), currency="EUR", quotation_unit="MWh", reference_date=d, observed_at=t
    )
    gas = SpreadLegObservation(
        leg_id="natural_gas", observable_id="PRICE.GAS.TTF", price=Decimal("30"), currency="EUR", quotation_unit="MWh", reference_date=d, observed_at=t
    )
    carbon = SpreadLegObservation(
        leg_id="carbon_emissions", observable_id="PRICE.EUA", price=Decimal("70"), currency="EUR", quotation_unit="tCO2e", reference_date=d, observed_at=t
    )

    spark = derive_spark_spread(
        spread_id="SPREAD.SPARK.DE",
        power_leg=power,
        gas_leg=gas,
        thermal_efficiency=Decimal("0.5"),
    )
    assert spark.value == Decimal("35")  # 95 - 2*30

    clean_spark = derive_clean_spark_spread(
        spread_id="SPREAD.CLEAN_SPARK.DE",
        power_leg=power,
        gas_leg=gas,
        carbon_leg=carbon,
        thermal_efficiency=Decimal("0.5"),
        emissions_intensity_tco2_per_mwh=Decimal("0.4"),
    )
    assert clean_spark.value == Decimal("7.0")  # 95 - 60 - 28

    # 3. Dark & Clean Dark spread with USD->EUR FX conversion on coal!
    # Coal = 100 USD/t, FX USD->EUR = 0.90 => 90 EUR/t; coal_tonnes_per_mwh = 0.35 => 31.50 EUR/MWh
    coal = SpreadLegObservation(
        leg_id="coal", observable_id="PRICE.API2", price=Decimal("100"), currency="USD", quotation_unit="t", reference_date=d, observed_at=t
    )
    # Missing FX rate must raise ValueError (never silently mix USD and EUR!)
    with pytest.raises(ValueError, match="FX rate"):
        derive_dark_spread(
            spread_id="SPREAD.DARK.NO_FX",
            power_leg=power,
            coal_leg=coal,
            coal_tonnes_per_mwh=Decimal("0.35"),
        )

    dark = derive_dark_spread(
        spread_id="SPREAD.DARK.DE",
        power_leg=power,
        coal_leg=coal,
        coal_tonnes_per_mwh=Decimal("0.35"),
        fx_rates={("USD", "EUR"): Decimal("0.90")},
    )
    assert dark.value == Decimal("63.50")  # 95 - 31.50
    assert dark.provenance is not None and dark.provenance.fx_rates_applied["USD->EUR"] == Decimal("0.90")

    clean_dark = derive_clean_dark_spread(
        spread_id="SPREAD.CLEAN_DARK.DE",
        power_leg=power,
        coal_leg=coal,
        carbon_leg=carbon,
        coal_tonnes_per_mwh=Decimal("0.35"),
        emissions_intensity_tco2_per_mwh=Decimal("0.85"),
        fx_rates={("USD", "EUR"): Decimal("0.90")},
    )
    assert clean_dark.value == Decimal("4.00")  # 95 - 31.50 - 59.50

    # 4. Soybean Crush spread via Core CRUSH_SPREAD convention
    # Meal = 350 USD/short_ton * 0.022 = 7.70 USD/bu
    # Oil = 50 US cents/lb * 0.01 * 11 = 5.50 USD/bu
    # Soybeans = 1200 US cents/bu * 0.01 * 1 = 12.00 USD/bu
    # Crush = 7.70 + 5.50 - 12.00 = 1.20 USD/bu
    crush = derive_crush_spread(
        spread_id="SPREAD.CRUSH.SOY",
        soybean_meal_leg=SpreadLegObservation(
            leg_id="soybean_meal", observable_id="PRICE.ZM", price=Decimal("350"), currency="USD", quotation_unit="short_ton", reference_date=d
        ),
        soybean_oil_leg=SpreadLegObservation(
            leg_id="soybean_oil", observable_id="PRICE.ZL", price=Decimal("50"), currency="USD", quotation_unit="USc/lb", reference_date=d
        ),
        soybeans_leg=SpreadLegObservation(
            leg_id="soybeans", observable_id="PRICE.ZS", price=Decimal("1200"), currency="USD", quotation_unit="USc/bu", reference_date=d
        ),
        unit_factors={
            "soybean_meal": Decimal("1"),
            "soybean_oil": Decimal("0.01"),
            "soybeans": Decimal("0.01"),
        },
    )
    assert crush.value == Decimal("1.20")


def test_location_basis_quality_intercommodity_freight_processing_and_ratio_spreads() -> None:
    d = date(2027, 6, 1)
    l1 = SpreadLegObservation(
        leg_id="leg1", observable_id="OBS.1", price=Decimal("100"), currency="USD", quotation_unit="bbl", reference_date=d, location="HUB_A", grade="GRADE_A"
    )
    l2 = SpreadLegObservation(
        leg_id="leg2", observable_id="OBS.2", price=Decimal("96"), currency="USD", quotation_unit="bbl", reference_date=d, location="HUB_B", grade="GRADE_B"
    )

    loc = derive_location_spread(
        l1,
        l2,
        spread_id="SPREAD.LOC",
        location_adjustments=(
            SpreadAdjustment(adjustment_type="pipeline_tariff", amount=Decimal("-0.50"), currency="USD", unit="bbl"),
        ),
    )
    assert loc.value == Decimal("3.50")

    qual = derive_quality_spread(
        l1,
        l2,
        spread_id="SPREAD.QUAL",
        grade_adjustments=(
            SpreadAdjustment(adjustment_type="sulphur_penalty", amount=Decimal("-0.25"), currency="USD", unit="bbl"),
        ),
    )
    assert qual.value == Decimal("3.75")

    bas = derive_basis_spread(l1, l2, spread_id="SPREAD.BASIS")
    assert bas.value == Decimal("4")

    inter = derive_intercommodity_spread(l1, l2, spread_id="SPREAD.INTER")
    assert inter.value == Decimal("4")

    frt = derive_freight_spread(
        SpreadLegObservation(leg_id="r1", observable_id="FRT.C3", price=Decimal("24.50"), currency="USD", quotation_unit="t", reference_date=d),
        SpreadLegObservation(leg_id="r2", observable_id="FRT.C5", price=Decimal("10.25"), currency="USD", quotation_unit="t", reference_date=d),
        spread_id="SPREAD.FRT.C3_C5",
    )
    assert frt.value == Decimal("14.25")

    proc = derive_processing_spread(
        spread_id="SPREAD.PROC.MARGIN",
        output_legs=(
            SpreadLegObservation(leg_id="out1", observable_id="OBS.OUT", price=Decimal("120"), currency="USD", quotation_unit="t", reference_date=d),
        ),
        input_legs=(
            SpreadLegObservation(leg_id="in1", observable_id="OBS.IN", price=Decimal("90"), currency="USD", quotation_unit="t", reference_date=d),
        ),
        target_currency="USD",
        target_unit="t",
        processing_adjustments=(
            SpreadAdjustment(adjustment_type="conversion_cost", amount=Decimal("-5"), currency="USD", unit="t"),
        ),
    )
    assert proc.value == Decimal("25")

    ratio = compute_price_ratio(l1, l2, spread_id="SPREAD.RATIO.1_2")
    assert ratio.quotation_mode is SpreadQuotationMode.RATIO
    assert ratio.value == Decimal("100") / Decimal("96")

    # Simple spread direct helper & all observed spread constructors
    simple = derive_simple_spread(l1, l2, spread_id="SPREAD.SIMPLE")
    assert simple.value == Decimal("4")
    assert create_observed_location_spread("S.L", value=Decimal("1"), currency="USD", quotation_unit="bbl", reference_date=d).category is SpreadCategory.LOCATION
    assert create_observed_basis_spread("S.B", value=Decimal("1"), currency="USD", quotation_unit="MMBtu", reference_date=d).category is SpreadCategory.BASIS
    assert create_observed_quality_spread("S.Q", value=Decimal("1"), currency="USD", quotation_unit="bbl", reference_date=d).category is SpreadCategory.QUALITY
    assert create_observed_intercommodity_spread("S.I", value=Decimal("1"), currency="USD", quotation_unit="bbl", reference_date=d).category is SpreadCategory.INTERCOMMODITY
    assert create_observed_crack_spread("S.CR", value=Decimal("20"), reference_date=d).category is SpreadCategory.CRACK
    assert create_observed_spark_spread("S.SP", value=Decimal("15"), reference_date=d).category is SpreadCategory.SPARK
    assert create_observed_dark_spread("S.DK", value=Decimal("12"), reference_date=d).category is SpreadCategory.DARK
    assert create_observed_clean_spark_spread("S.CS", value=Decimal("5"), reference_date=d).category is SpreadCategory.CLEAN_SPARK
    assert create_observed_clean_dark_spread("S.CD", value=Decimal("3"), reference_date=d).category is SpreadCategory.CLEAN_DARK
    assert create_observed_crush_spread("S.CU", value=Decimal("1.2"), reference_date=d).category is SpreadCategory.CRUSH
    assert create_observed_freight_spread("S.F", value=Decimal("5000"), reference_date=d).category is SpreadCategory.FREIGHT
    assert create_observed_processing_spread("S.P", value=Decimal("25"), currency="USD", quotation_unit="t", reference_date=d).origin_kind is SpreadOriginKind.DIRECTLY_OBSERVED
