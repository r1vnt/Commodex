"""Comprehensive unit tests for Section 13 — Commodity Spread Payoffs."""

from __future__ import annotations

import importlib
from decimal import Decimal

import pytest

from commodex.core.conventions.enums import RoundingMode
from commodex.instruments.payoffs.enums import EvaluationStatus
from commodex.instruments.payoffs.linear.base import RoundingConfig
from commodex.instruments.payoffs.spread import (
    AverageSpreadOptionPayoff,
    BasisSpreadPayoff,
    ButterflySpreadPayoff,
    CalendarSpreadPayoff,
    CleanDarkSpreadPayoff,
    CleanSparkSpreadPayoff,
    CondorSpreadPayoff,
    CrackSpreadPayoff,
    CrushSpreadPayoff,
    DarkSpreadPayoff,
    FreightSpreadPayoff,
    IntercommoditySpreadPayoff,
    InterexchangeSpreadPayoff,
    InterseasonSpreadPayoff,
    LegNormalisationSpec,
    LinearSpreadPayoff,
    LocationSpreadPayoff,
    MultiLegSpreadPayoff,
    ProcessingInputLeg,
    ProcessingOutputLeg,
    ProcessingSpreadPayoff,
    QualitySpreadPayoff,
    RatioSpreadPayoff,
    RefiningSpreadPayoff,
    SparkSpreadPayoff,
    SpreadCallOptionPayoff,
    SpreadLegSpec,
    SpreadPayoffMode,
    SpreadPutOptionPayoff,
    WeightedSpreadPayoff,
    validate_spread_payoff,
)

ALL_28_SUBMODULES = (
    "base",
    "linear",
    "calendar",
    "interseason",
    "location",
    "basis",
    "quality",
    "intercommodity",
    "interexchange",
    "crack",
    "spark",
    "dark",
    "clean_spark",
    "clean_dark",
    "crush",
    "processing",
    "refining",
    "freight",
    "ratio",
    "butterfly",
    "condor",
    "multi_leg",
    "spread_call",
    "spread_put",
    "average_spread",
    "weighted_spread",
    "normalisation",
    "validation",
)


def test_all_29_spread_modules_importable() -> None:
    root = importlib.import_module("commodex.instruments.payoffs.spread")
    assert root is not None
    for name in ALL_28_SUBMODULES:
        mod = importlib.import_module(f"commodex.instruments.payoffs.spread.{name}")
        assert mod is not None


# ---------------------------------------------------------------------------
# 13.5 — Exact Clean Spark Spread Worked Example
# ---------------------------------------------------------------------------


def test_section_13_5_clean_spark_spread_worked_example() -> None:
    css = CleanSparkSpreadPayoff(
        payoff_id="eu-css-call",
        currency="EUR",
        mode=SpreadPayoffMode.CALL,
        power_price_key="power",
        gas_price_key="gas",
        carbon_price_key="carbon",
        efficiency=Decimal("0.55"),
        thermal_emissions_factor=Decimal("0.20"),
        strike=Decimal("5"),
        quantity=Decimal("1"),
        rounding=RoundingConfig(decimals=2, rounding_mode=RoundingMode.HALF_UP),
        spread_unit="EUR/MWh",
    )
    env = {"power": Decimal("100"), "gas": Decimal("35"), "carbon": Decimal("80")}
    sp = css.compute_spread(env)
    assert sp.is_complete
    contribs = dict(sp.leg_contributions)
    assert contribs["power_revenue"] == Decimal("100")
    assert contribs["fuel_input_cost"].quantize(Decimal("0.01")) == Decimal("-63.64")
    assert contribs["emissions_cost"].quantize(Decimal("0.01")) == Decimal("-29.09")
    assert sp.spread_value is not None
    assert sp.spread_value.quantize(Decimal("0.01")) == Decimal("7.27")

    res = css.evaluate(env)
    assert res.status is EvaluationStatus.COMPLETE
    assert res.value == Decimal("2.27")
    assert res.currency == "EUR"

    # Must reject missing heat_rate/efficiency or missing emissions factor (no hardcoded assumptions!)
    with pytest.raises(ValueError):
        CleanSparkSpreadPayoff(
            payoff_id="bad-css",
            currency="EUR",
            power_price_key="p",
            gas_price_key="g",
            carbon_price_key="c",
            thermal_emissions_factor=Decimal("0.20"),
        )
    with pytest.raises(ValueError):
        CleanSparkSpreadPayoff(
            payoff_id="bad-css-2",
            currency="EUR",
            power_price_key="p",
            gas_price_key="g",
            carbon_price_key="c",
            efficiency=Decimal("0.55"),
        )


# ---------------------------------------------------------------------------
# 13.4 — Processing, Crack, Refining, Crush, Spark, Dark, Clean Dark
# ---------------------------------------------------------------------------


def test_processing_crack_refining_crush_spark_dark_and_clean_dark() -> None:
    # 3-2-1 Crack spread with explicit gallon -> barrel quotation scaling (42 gal/bbl)
    gal_to_bbl = LegNormalisationSpec(quotation_factor=Decimal("42"))
    crack = CrackSpreadPayoff.three_two_one(
        payoff_id="crack-321",
        gasoline_price_key="rbob_gal",
        distillate_price_key="ulsd_gal",
        crude_price_key="wti_bbl",
        currency="USD",
        gasoline_ratio=Decimal("2"),
        distillate_ratio=Decimal("1"),
        crude_ratio=Decimal("3"),
        gasoline_normalisation=gal_to_bbl,
        distillate_normalisation=gal_to_bbl,
        mode=SpreadPayoffMode.CALL,
        strike=Decimal("15"),
        quantity=Decimal("1000"),
    )
    # 2*(2.50*42=105) + 1*(2.40*42=100.8) = 310.8 / 3 = 103.6 - 80 = 23.6; max(23.6 - 15, 0)*1000 = 8600
    r_crack = crack.evaluate({"rbob_gal": Decimal("2.50"), "ulsd_gal": Decimal("2.40"), "wti_bbl": Decimal("80")})
    assert r_crack.value == Decimal("8600.00")

    # Crush spread (oilseed processing)
    crush = CrushSpreadPayoff.oilseed_crush(
        payoff_id="soy-crush",
        meal_price_key="meal",
        oil_price_key="oil",
        seed_price_key="beans",
        meal_yield=Decimal("0.80"),
        oil_yield=Decimal("0.18"),
        seed_input=Decimal("1"),
        additional_cost=Decimal("20"),
        currency="USD",
    )
    # 0.80*400 + 0.18*1000 - 450 - 20 = 320 + 180 - 470 = 30
    assert crush.evaluate({"meal": Decimal("400"), "oil": Decimal("1000"), "beans": Decimal("450")}).value == Decimal("30.00")

    # Refining & generic Processing spread
    ref = RefiningSpreadPayoff(
        payoff_id="ref-margin",
        currency="USD",
        outputs=(
            ProcessingOutputLeg(leg_id="gasoline", price_key="gas", yield_ratio=Decimal("0.45")),
            ProcessingOutputLeg(leg_id="diesel", price_key="dsl", yield_ratio=Decimal("0.35")),
            ProcessingOutputLeg(leg_id="jet", price_key="jet", yield_ratio=Decimal("0.15")),
        ),
        inputs=(
            ProcessingInputLeg(leg_id="crude", price_key="brent", input_ratio=Decimal("1")),
        ),
        additional_cost=Decimal("4"),
    )
    # 0.45*100 + 0.35*100 + 0.15*100 - 80 - 4 = 95 - 84 = 11
    assert isinstance(ref, ProcessingSpreadPayoff)
    assert ref.evaluate({"gas": Decimal("100"), "dsl": Decimal("100"), "jet": Decimal("100"), "brent": Decimal("80")}).value == Decimal("11.00")

    # Spark, Dark & Clean Dark
    spark = SparkSpreadPayoff(
        payoff_id="uk-spark", currency="GBP", power_price_key="pw", gas_price_key="nbp", heat_rate=Decimal("2")
    )
    assert spark.evaluate({"pw": Decimal("100"), "nbp": Decimal("40")}).value == Decimal("20")

    dark = DarkSpreadPayoff(
        payoff_id="de-dark",
        currency="EUR",
        power_price_key="pw",
        coal_price_key="api2",
        efficiency=Decimal("0.40"),
        coal_mwh_thermal_per_unit=Decimal("7"),  # 7 MWh thermal per tonne coal
    )
    # heat_rate = 2.5; coal_coeff = 2.5 / 7; power=100, coal=140 -> 100 - 50 = 50
    dark_val = dark.evaluate({"pw": Decimal("100"), "api2": Decimal("140")}).value
    assert dark_val is not None and abs(dark_val - Decimal("50")) < Decimal("1e-24")

    cdark = CleanDarkSpreadPayoff(
        payoff_id="de-cdark",
        currency="EUR",
        power_price_key="pw",
        coal_price_key="api2",
        carbon_price_key="eua",
        efficiency=Decimal("0.40"),
        coal_mwh_thermal_per_unit=Decimal("7"),
        electric_emissions_factor=Decimal("0.85"),
    )
    # 100 - 50 - 0.85*80 = 50 - 68 = -18
    cdark_val = cdark.evaluate({"pw": Decimal("100"), "api2": Decimal("140"), "eua": Decimal("80")}).value
    assert cdark_val is not None and abs(cdark_val - Decimal("-18")) < Decimal("1e-24")


# ---------------------------------------------------------------------------
# 13.3 — Market & Curve Spreads, Normalisation, Generic Options & Validation
# ---------------------------------------------------------------------------


def test_market_curve_normalised_average_and_validation_spreads() -> None:
    assert CalendarSpreadPayoff(payoff_id="cal", currency="USD", near_price_key="m1", deferred_price_key="m2").evaluate(
        {"m1": Decimal("82"), "m2": Decimal("80")}
    ).value == Decimal("2")

    assert InterseasonSpreadPayoff(
        payoff_id="sw", currency="EUR", summer_price_key="sum", winter_price_key="win", summer_minus_winter=False
    ).evaluate({"sum": Decimal("32"), "win": Decimal("40")}).value == Decimal("8")

    assert LocationSpreadPayoff(
        payoff_id="loc", currency="USD", primary_location_key="brent", secondary_location_key="wti", additional_cost=Decimal("1.50")
    ).evaluate({"brent": Decimal("85"), "wti": Decimal("80")}).value == Decimal("3.50")

    assert BasisSpreadPayoff(payoff_id="bas", currency="USD", local_price_key="waha", benchmark_price_key="hh").evaluate(
        {"waha": Decimal("1.80"), "hh": Decimal("2.50")}
    ).value == Decimal("-0.70")

    assert QualitySpreadPayoff(payoff_id="qual", currency="USD", primary_grade_key="sweet", secondary_grade_key="sour").evaluate(
        {"sweet": Decimal("84"), "sour": Decimal("81")}
    ).value == Decimal("3")

    # Cross-currency Intercommodity spread (EUR/MWh converted to USD/MWh via EURUSD)
    ic = IntercommoditySpreadPayoff(
        payoff_id="ic-fx",
        currency="USD",
        primary_commodity_key="ttf_eur",
        secondary_commodity_key="hh_usd",
        primary_normalisation=LegNormalisationSpec(
            source_currency="EUR", target_currency="USD", fx_reference="EURUSD"
        ),
    )
    assert ic.evaluate({"ttf_eur": Decimal("30"), "hh_usd": Decimal("10"), "EURUSD": Decimal("1.10")}).value == Decimal("23.00")

    # Interexchange with Core Units conversion (USD/kg -> USD/tonne)
    ix = InterexchangeSpreadPayoff(
        payoff_id="ix-copper",
        currency="USD",
        venue_a_price_key="lme_tonne",
        venue_b_price_key="shfe_kg",
        venue_b_normalisation=LegNormalisationSpec(source_unit="USD/kg", target_unit="USD/tonne"),
    )
    assert ix.evaluate({"lme_tonne": Decimal("9200"), "shfe_kg": Decimal("9")}).value == Decimal("200")

    assert FreightSpreadPayoff(payoff_id="frt", currency="USD", route_a_key="td3", route_b_key="td20").evaluate(
        {"td3": Decimal("18"), "td20": Decimal("15")}
    ).value == Decimal("3")

    assert RatioSpreadPayoff(
        payoff_id="rat", currency="USD", leg_1_key="p1", leg_2_key="p2", ratio_1=Decimal("2"), ratio_2=Decimal("1")
    ).evaluate({"p1": Decimal("50"), "p2": Decimal("80")}).value == Decimal("20")

    # Butterfly (1 : -2 : 1) & Condor (1 : -1 : -1 : 1)
    assert ButterflySpreadPayoff(
        payoff_id="fly", currency="USD", front_price_key="m1", belly_price_key="m2", back_price_key="m3"
    ).evaluate({"m1": Decimal("82"), "m2": Decimal("80"), "m3": Decimal("79")}).value == Decimal("1")

    assert CondorSpreadPayoff(
        payoff_id="cnd", currency="USD", leg_1_key="m1", leg_2_key="m2", leg_3_key="m3", leg_4_key="m4"
    ).evaluate({"m1": Decimal("85"), "m2": Decimal("82"), "m3": Decimal("80"), "m4": Decimal("79")}).value == Decimal("2")

    # Generic Linear, Call, Put, Average, Weighted & Multi-Leg
    legs = (
        SpreadLegSpec(leg_id="a", price_key="pa", coefficient=Decimal("1")),
        SpreadLegSpec(leg_id="b", price_key="pb", coefficient=Decimal("-1")),
    )
    assert LinearSpreadPayoff(payoff_id="lin", currency="USD", legs=legs, strike=Decimal("2"), quantity=Decimal("100")).evaluate(
        {"pa": Decimal("85"), "pb": Decimal("80")}
    ).value == Decimal("300")
    assert SpreadCallOptionPayoff(payoff_id="sc", currency="USD", legs=legs, strike=Decimal("2"), quantity=Decimal("100")).evaluate(
        {"pa": Decimal("85"), "pb": Decimal("80")}
    ).value == Decimal("300")
    assert SpreadPutOptionPayoff(payoff_id="sp", currency="USD", legs=legs, strike=Decimal("8"), quantity=Decimal("100")).evaluate(
        {"pa": Decimal("85"), "pb": Decimal("80")}
    ).value == Decimal("300")
    assert AverageSpreadOptionPayoff(
        payoff_id="avg-sp", currency="USD", legs=legs, mode=SpreadPayoffMode.CALL, strike=Decimal("5"), quantity=Decimal("100")
    ).evaluate({"pa": [Decimal("88"), Decimal("92")], "pb": [Decimal("78"), Decimal("82")]}).value == Decimal("500")
    assert WeightedSpreadPayoff(payoff_id="wsp", currency="USD", legs=legs).evaluate({"pa": Decimal("10"), "pb": Decimal("7")}).value == Decimal("3")
    ml = MultiLegSpreadPayoff(payoff_id="ml", currency="USD", legs=legs)
    assert validate_spread_payoff(ml, raise_on_error=True).is_valid
