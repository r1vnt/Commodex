"""Unit tests for Section 24 — Weather Payoffs (payoffs/weather/)."""

from __future__ import annotations

import importlib
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.observables.weather import (
    DroughtIndexKind,
    SpatialAggregationMethod,
    StationSubstitutionRule,
    StationWeight,
    TemperatureMethodology,
    TemperatureUnit,
    WeatherQualityFlag,
    WindSpeedUnit,
    create_drought_observation,
    create_mean_temperature,
    create_minimum_temperature,
    create_rainfall_observation,
    create_snowfall_observation,
    create_solar_irradiance_observation,
    create_wind_speed_observation,
)
from commodex.instruments.payoffs.context import PayoffContext
from commodex.instruments.payoffs.enums import EvaluationMode, EvaluationStatus, PayoffRight
from commodex.instruments.payoffs.weather import (
    CATPayoff,
    CDDPayoff,
    DroughtProtectionPayoff,
    FrostProtectionPayoff,
    GDDPayoff,
    HDDPayoff,
    RainfallPayoff,
    SnowfallPayoff,
    SolarAggregationMode,
    SolarProtectionPayoff,
    TemperatureIndexKind,
    TemperatureOptionPayoff,
    TemperatureSwapPayoff,
    WeatherBasketPayoff,
    WeatherCappedPayoff,
    WeatherCapSpec,
    WeatherDigitalPayoff,
    WeatherFlooredPayoff,
    WeatherFloorSpec,
    WeatherObservationResolutionConfig,
    WeatherPayoffStructure,
    WeatherProductionShortfallPayoff,
    WeatherTriggerDirection,
    WindAggregationMode,
    WindProtectionPayoff,
    validate_weather_payoff,
)

UTC = timezone.utc


def _ctx(values: dict[str, object]) -> PayoffContext:
    return PayoffContext(
        evaluation_mode=EvaluationMode.SCENARIO,
        effective_at=datetime(2026, 9, 1, 12, 0, tzinfo=UTC),
        knowledge_time=datetime(2026, 9, 1, 12, 0, tzinfo=UTC),
        hypothetical_observations=values,
    )


@pytest.mark.parametrize(
    "module_name",
    [
        "commodex.instruments.payoffs.weather",
        "commodex.instruments.payoffs.weather.base",
        "commodex.instruments.payoffs.weather.hdd",
        "commodex.instruments.payoffs.weather.cdd",
        "commodex.instruments.payoffs.weather.cat",
        "commodex.instruments.payoffs.weather.growing_degree_days",
        "commodex.instruments.payoffs.weather.rainfall",
        "commodex.instruments.payoffs.weather.snowfall",
        "commodex.instruments.payoffs.weather.wind",
        "commodex.instruments.payoffs.weather.solar",
        "commodex.instruments.payoffs.weather.frost",
        "commodex.instruments.payoffs.weather.drought",
        "commodex.instruments.payoffs.weather.temperature_swap",
        "commodex.instruments.payoffs.weather.temperature_option",
        "commodex.instruments.payoffs.weather.weather_digital",
        "commodex.instruments.payoffs.weather.weather_basket",
        "commodex.instruments.payoffs.weather.production_shortfall",
        "commodex.instruments.payoffs.weather.caps",
        "commodex.instruments.payoffs.weather.floors",
        "commodex.instruments.payoffs.weather.validation",
    ],
)
def test_all_20_weather_modules_importable(module_name: str) -> None:
    assert importlib.import_module(module_name) is not None


def test_hdd_cdd_cat_gdd_and_station_substitution_with_forecast_guard() -> None:
    # Daily temperatures in Celsius at station LONDON_HEATHROW: 10C, 15C, 20C
    t1 = create_mean_temperature("T1", station_reference="LON", value=Decimal("10"), unit=TemperatureUnit.CELSIUS, observation_date=date(2026, 1, 1))
    t2 = create_mean_temperature("T2", station_reference="LON", value=Decimal("15"), unit=TemperatureUnit.CELSIUS, observation_date=date(2026, 1, 2))
    t3 = create_mean_temperature("T3", station_reference="LON", value=Decimal("20"), unit=TemperatureUnit.CELSIUS, observation_date=date(2026, 1, 3))

    # HDD with explicit contractual base 18C: max(18-10,0)=8, max(18-15,0)=3, max(18-20,0)=0 => HDD = 11
    # Call with strike K=6, tick M=5000 EUR/HDD => 5000 * (11 - 6) = 25,000 EUR
    hdd = HDDPayoff(
        payoff_id="wx.hdd.lon",
        currency="EUR",
        observations_key="TEMPS",
        base_temperature=Decimal("18"),
        base_unit=TemperatureUnit.CELSIUS,
        methodology=TemperatureMethodology.MIN_MAX_AVERAGE,
        strike=Decimal("6"),
        tick_size=Decimal("5000"),
        structure=WeatherPayoffStructure.CALL,
    )
    res_hdd = hdd.evaluate(_ctx({"TEMPS": (t1, t2, t3)}))
    assert res_hdd.status is EvaluationStatus.COMPLETE
    assert res_hdd.quantity == Decimal("11")
    assert res_hdd.value == Decimal("25000")
    assert validate_weather_payoff(hdd).is_valid

    # Forecast mixing blocked by default
    t_fc = create_mean_temperature("TFC", station_reference="LON", value=Decimal("5"), unit=TemperatureUnit.CELSIUS, observation_date=date(2026, 1, 4), is_forecast=True)
    with pytest.raises(ValueError, match="Forecast"):
        hdd.evaluate(_ctx({"TEMPS": (t1, t_fc)}))

    # Station substitution when primary station fails quality flag
    t2_bad = create_mean_temperature(
        "T2_BAD",
        station_reference="LON",
        value=Decimal("99"),
        unit=TemperatureUnit.CELSIUS,
        observation_date=date(2026, 1, 2),
        quality_flags=(WeatherQualityFlag.SUSPECT,),
    )
    t2_backup = create_mean_temperature(
        "T2_BAK",
        station_reference="GAT",
        value=Decimal("14"),  # +1C bias adjustment => 15C
        unit=TemperatureUnit.CELSIUS,
        observation_date=date(2026, 1, 2),
    )
    hdd_sub = HDDPayoff(
        payoff_id="wx.hdd.lon.sub",
        currency="EUR",
        observations_key="TEMPS",
        base_temperature=Decimal("18"),
        base_unit=TemperatureUnit.CELSIUS,
        methodology=TemperatureMethodology.MIN_MAX_AVERAGE,
        strike=Decimal("6"),
        tick_size=Decimal("5000"),
        resolution_config=WeatherObservationResolutionConfig(
            station_reference="LON",
            substitution_rules=(
                StationSubstitutionRule(
                    rule_id="LON_TO_GAT",
                    primary_station_id="LON",
                    backup_station_id="GAT",
                    additive_offset=Decimal("1"),
                ),
            ),
        ),
    )
    assert hdd_sub.evaluate(_ctx({"TEMPS": (t1, t2_bad, t2_backup, t3)})).value == Decimal("25000")

    # CDD with base 65F (Celsius observations converted via observables/weather: 20C=68F => 3 CDD, 25C=77F => 12 CDD => 15 CDD)
    s1 = create_mean_temperature("S1", station_reference="NYC", value=Decimal("20"), unit=TemperatureUnit.CELSIUS, observation_date=date(2026, 7, 1))
    s2 = create_mean_temperature("S2", station_reference="NYC", value=Decimal("25"), unit=TemperatureUnit.CELSIUS, observation_date=date(2026, 7, 2))
    cdd = CDDPayoff(
        payoff_id="wx.cdd.nyc",
        currency="USD",
        observations_key="SUM_T",
        base_temperature=Decimal("65"),
        base_unit=TemperatureUnit.FAHRENHEIT,
        methodology=TemperatureMethodology.MIN_MAX_AVERAGE,
        strike=Decimal("10"),
        tick_size=Decimal("1000"),
        structure=WeatherPayoffStructure.CALL,
    )
    assert cdd.evaluate(_ctx({"SUM_T": (s1, s2)})).value == Decimal("5000")

    # CAT: 10 + 15 + 20 = 45C; swap vs strike 40C at 200 EUR/C => +1000 EUR
    cat = CATPayoff(
        payoff_id="wx.cat.lon",
        currency="EUR",
        observations_key="TEMPS",
        target_unit=TemperatureUnit.CELSIUS,
        strike=Decimal("40"),
        tick_size=Decimal("200"),
        structure=WeatherPayoffStructure.SWAP,
    )
    assert cat.evaluate(_ctx({"TEMPS": (t1, t2, t3)})).value == Decimal("1000")

    # GDD with base 10C, upper cap 30C: temps 15C -> 5, 35C (capped at 30) -> 20 => GDD = 25; call K=20, M=100 => 500 USD
    g1 = create_mean_temperature("G1", station_reference="IA", value=Decimal("15"), unit=TemperatureUnit.CELSIUS, observation_date=date(2026, 6, 1))
    g2 = create_mean_temperature("G2", station_reference="IA", value=Decimal("35"), unit=TemperatureUnit.CELSIUS, observation_date=date(2026, 6, 2))
    gdd = GDDPayoff(
        payoff_id="wx.gdd.corn",
        currency="USD",
        observations_key="G_T",
        base_temperature=Decimal("10"),
        base_unit=TemperatureUnit.CELSIUS,
        methodology=TemperatureMethodology.MIN_MAX_AVERAGE,
        upper_cap_temperature=Decimal("30"),
        strike=Decimal("20"),
        tick_size=Decimal("100"),
    )
    assert gdd.evaluate(_ctx({"G_T": (g1, g2)})).value == Decimal("500")


def test_rainfall_snowfall_wind_solar_frost_and_drought() -> None:
    # Rainfall: 20 mm + 35 mm = 55 mm; Call K=40 mm, M=500 => 7,500 USD
    r1 = create_rainfall_observation("R1", station_reference="ST1", value=Decimal("20"), unit="mm", observation_date=date(2026, 5, 1))
    r2 = create_rainfall_observation("R2", station_reference="ST1", value=Decimal("35"), unit="mm", observation_date=date(2026, 5, 2))
    rain = RainfallPayoff(
        payoff_id="wx.rain",
        currency="USD",
        observations_key="RAIN",
        strike=Decimal("40"),
        tick_size=Decimal("500"),
        target_unit="mm",
        structure=WeatherPayoffStructure.CALL,
    )
    assert rain.evaluate(_ctx({"RAIN": (r1, r2)})).value == Decimal("7500")

    # Snowfall: 15 cm + 25 cm = 40 cm; Call K=30 cm, M=1000 => 10,000 USD
    sn1 = create_snowfall_observation("SN1", station_reference="ALP", value=Decimal("15"), unit="cm", observation_date=date(2026, 1, 10))
    sn2 = create_snowfall_observation("SN2", station_reference="ALP", value=Decimal("25"), unit="cm", observation_date=date(2026, 1, 11))
    snow = SnowfallPayoff(
        payoff_id="wx.snow",
        currency="EUR",
        observations_key="SNOW",
        strike=Decimal("30"),
        tick_size=Decimal("1000"),
        target_unit="cm",
    )
    assert snow.evaluate(_ctx({"SNOW": (sn1, sn2)})).value == Decimal("10000")

    # Wind protection put: mean wind speed (m/s) = (4 + 6)/2 = 5 m/s vs strike 7 m/s, M=10,000 => 20,000 EUR
    w1 = create_wind_speed_observation("W1", station_reference="NS1", value=Decimal("4"), unit=WindSpeedUnit.METRES_PER_SECOND, observation_date=date(2026, 3, 1))
    w2 = create_wind_speed_observation("W2", station_reference="NS1", value=Decimal("6"), unit=WindSpeedUnit.METRES_PER_SECOND, observation_date=date(2026, 3, 2))
    wind = WindProtectionPayoff(
        payoff_id="wx.wind.put",
        currency="EUR",
        observations_key="WIND",
        strike=Decimal("7"),
        tick_size=Decimal("10000"),
        structure=WeatherPayoffStructure.PUT,
        aggregation_mode=WindAggregationMode.MEAN,
        target_wind_unit=WindSpeedUnit.METRES_PER_SECOND,
    )
    assert wind.evaluate(_ctx({"WIND": (w1, w2)})).value == Decimal("20000")

    # Solar protection put: cumulative irradiance 3.5 + 4.5 = 8.0 kWh/m2 vs strike 10.0, M=2000 => 4,000 EUR
    sol1 = create_solar_irradiance_observation("SO1", station_reference="ES1", value=Decimal("3.5"), unit="kWh/m2", observation_date=date(2026, 6, 1))
    sol2 = create_solar_irradiance_observation("SO2", station_reference="ES1", value=Decimal("4.5"), unit="kWh/m2", observation_date=date(2026, 6, 2))
    solar = SolarProtectionPayoff(
        payoff_id="wx.solar.put",
        currency="EUR",
        observations_key="SOL",
        strike=Decimal("10"),
        tick_size=Decimal("2000"),
        structure=WeatherPayoffStructure.PUT,
        aggregation_mode=SolarAggregationMode.SUM,
        expected_unit="kWh/m2",
    )
    assert solar.evaluate(_ctx({"SOL": (sol1, sol2)})).value == Decimal("4000.0")

    # Frost protection: daily min temps -2C, 1C, -0.5C, 0C vs frost_threshold 0C => 3 frost days; Call K=1, M=5000 => 10,000 USD
    f_obs = (
        create_minimum_temperature("F1", station_reference="BR", value=Decimal("-2"), unit=TemperatureUnit.CELSIUS, observation_date=date(2026, 7, 1)),
        create_minimum_temperature("F2", station_reference="BR", value=Decimal("1"), unit=TemperatureUnit.CELSIUS, observation_date=date(2026, 7, 2)),
        create_minimum_temperature("F3", station_reference="BR", value=Decimal("-0.5"), unit=TemperatureUnit.CELSIUS, observation_date=date(2026, 7, 3)),
        create_minimum_temperature("F4", station_reference="BR", value=Decimal("0"), unit=TemperatureUnit.CELSIUS, observation_date=date(2026, 7, 4)),
    )
    frost = FrostProtectionPayoff(
        payoff_id="wx.frost.coffee",
        currency="USD",
        observations_key="MIN_T",
        frost_threshold=Decimal("0"),
        threshold_unit=TemperatureUnit.CELSIUS,
        strike=Decimal("1"),
        tick_size=Decimal("5000"),
    )
    assert frost.evaluate(_ctx({"MIN_T": f_obs})).value == Decimal("10000")

    # Drought protection put on SPI: observed -2.1 vs strike -1.5, M=100,000 => 60,000 USD
    d_obs = create_drought_observation("DR1", station_reference="CA", value=Decimal("-2.1"), index_kind=DroughtIndexKind.SPI, observation_date=date(2026, 8, 1))
    drought = DroughtProtectionPayoff(
        payoff_id="wx.drought.spi",
        currency="USD",
        observations_key="SPI",
        drought_index_kind=DroughtIndexKind.SPI,
        strike=Decimal("-1.5"),
        tick_size=Decimal("100000"),
        structure=WeatherPayoffStructure.PUT,
    )
    assert drought.evaluate(_ctx({"SPI": d_obs})).value == Decimal("60000.0")


def test_temperature_swap_option_digital_basket_production_shortfall_and_caps_floors() -> None:
    t1 = create_mean_temperature("T1", station_reference="CHI", value=Decimal("50"), unit=TemperatureUnit.FAHRENHEIT, observation_date=date(2026, 1, 1))
    t2 = create_mean_temperature("T2", station_reference="CHI", value=Decimal("55"), unit=TemperatureUnit.FAHRENHEIT, observation_date=date(2026, 1, 2))
    # HDD base 65F: 15 + 10 = 25 HDD

    tswap = TemperatureSwapPayoff(
        payoff_id="wx.tswap",
        currency="USD",
        observations_key="T",
        index_kind=TemperatureIndexKind.HDD,
        temperature_unit=TemperatureUnit.FAHRENHEIT,
        base_temperature=Decimal("65"),
        methodology=TemperatureMethodology.MIN_MAX_AVERAGE,
        fixed_strike=Decimal("20"),
        tick_size=Decimal("1000"),
    )
    assert tswap.evaluate(_ctx({"T": (t1, t2)})).value == Decimal("5000")

    topt = TemperatureOptionPayoff(
        payoff_id="wx.topt",
        currency="USD",
        observations_key="T",
        index_kind=TemperatureIndexKind.HDD,
        option_type=PayoffRight.CALL,
        temperature_unit=TemperatureUnit.FAHRENHEIT,
        base_temperature=Decimal("65"),
        methodology=TemperatureMethodology.MIN_MAX_AVERAGE,
        strike=Decimal("18"),
        tick_size=Decimal("1000"),
    )
    # Uncapped = 7000; wrapped in WeatherCappedPayoff(5000) => 5000; WeatherFlooredPayoff(8000) => 8000
    assert topt.evaluate(_ctx({"T": (t1, t2)})).value == Decimal("7000")
    capped = WeatherCappedPayoff(
        payoff_id="wx.topt.cap",
        currency="USD",
        underlying_payoff=topt,
        cap_spec=WeatherCapSpec(cap_amount=Decimal("5000")),
    )
    assert capped.evaluate(_ctx({"T": (t1, t2)})).value == Decimal("5000")
    floored = WeatherFlooredPayoff(
        payoff_id="wx.topt.floor",
        currency="USD",
        underlying_payoff=topt,
        floor_spec=WeatherFloorSpec(floor_amount=Decimal("8000")),
    )
    assert floored.evaluate(_ctx({"T": (t1, t2)})).value == Decimal("8000")

    # Weather Digital (threshold & range)
    dig = WeatherDigitalPayoff(
        payoff_id="wx.digital",
        currency="USD",
        observations_key="HDD_IDX",
        payout_amount=Decimal("250000"),
        trigger_direction=WeatherTriggerDirection.AT_OR_ABOVE,
        threshold=Decimal("1000"),
    )
    assert dig.evaluate(_ctx({"HDD_IDX": Decimal("1000")})).value == Decimal("250000")
    assert dig.evaluate(_ctx({"HDD_IDX": Decimal("999")})).value == Decimal("0")

    # Multi-station Weather Basket: 60% Station A + 40% Station B -> regional daily temperature -> HDD base 18C
    # Day 1: A=10C, B=15C => regional = 0.6*10 + 0.4*15 = 12C => HDD = 6
    # Day 2: A=12C, B=17C => regional = 0.6*12 + 0.4*17 = 14C => HDD = 4
    # Total regional HDD = 10; Call K=7, M=2000 EUR => 6000 EUR
    basket_obs = (
        create_mean_temperature("A1", station_reference="ST_A", value=Decimal("10"), unit=TemperatureUnit.CELSIUS, observation_date=date(2026, 1, 1)),
        create_mean_temperature("B1", station_reference="ST_B", value=Decimal("15"), unit=TemperatureUnit.CELSIUS, observation_date=date(2026, 1, 1)),
        create_mean_temperature("A2", station_reference="ST_A", value=Decimal("12"), unit=TemperatureUnit.CELSIUS, observation_date=date(2026, 1, 2)),
        create_mean_temperature("B2", station_reference="ST_B", value=Decimal("17"), unit=TemperatureUnit.CELSIUS, observation_date=date(2026, 1, 2)),
    )
    basket = WeatherBasketPayoff(
        payoff_id="wx.basket.eu",
        currency="EUR",
        observations_key="BASKET",
        region_reference="EU_CORE",
        station_weights=(
            StationWeight(station_id="ST_A", weight=Decimal("0.60")),
            StationWeight(station_id="ST_B", weight=Decimal("0.40")),
        ),
        aggregation_method=SpatialAggregationMethod.POPULATION_WEIGHTED,
        index_kind=TemperatureIndexKind.HDD,
        temperature_unit=TemperatureUnit.CELSIUS,
        base_temperature=Decimal("18"),
        methodology=TemperatureMethodology.MIN_MAX_AVERAGE,
        strike=Decimal("7"),
        tick_size=Decimal("2000"),
    )
    b_res = basket.evaluate(_ctx({"BASKET": basket_obs}))
    assert b_res.quantity == Decimal("10.00")
    assert b_res.value == Decimal("6000.00")

    # Dual-trigger Weather-Linked Production Shortfall (wind farm: target 1000 MWh, actual 750 MWh, 80 EUR/MWh)
    # Triggers ONLY when wind index < 6.0 m/s
    prod = WeatherProductionShortfallPayoff(
        payoff_id="wx.prod.wind_hedge",
        currency="EUR",
        actual_production_key="GEN_MWH",
        target_production=Decimal("1000"),
        payout_per_unit=Decimal("80"),
        weather_observations_key="WIND_IDX",
        weather_threshold=Decimal("6"),
        weather_trigger_direction=WeatherTriggerDirection.BELOW,
    )
    # Low wind (5.0 < 6.0) + shortfall 250 MWh => 250 * 80 = 20,000 EUR
    assert prod.evaluate(_ctx({"GEN_MWH": Decimal("750"), "WIND_IDX": Decimal("5")})).value == Decimal("20000")
    # High wind (7.5 >= 6.0) => mechanical outage, weather trigger NOT met => 0 EUR
    assert prod.evaluate(_ctx({"GEN_MWH": Decimal("750"), "WIND_IDX": Decimal("7.5")})).value == Decimal("0")
    assert validate_weather_payoff(prod).is_valid
