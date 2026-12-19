"""Unit tests for Section 24 — Weather observables (observables/weather/)."""

from __future__ import annotations

import importlib
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.observables.weather import (
    DroughtIndexKind,
    ForecastType,
    IrradianceComponent,
    PressureUnit,
    SpatialAggregationMethod,
    StationSubstitutionReason,
    StationSubstitutionRule,
    StationWeight,
    TemperatureMethodology,
    TemperatureUnit,
    WeatherIndexKind,
    WeatherObservationRegistry,
    WeatherQualityFlag,
    WeatherStationDefinition,
    WeatherStationRegistry,
    WeatherVariable,
    WindSpeedUnit,
    accumulate_precipitation,
    accumulate_rainfall,
    accumulate_snowfall,
    aggregate_stations,
    apply_station_substitution,
    compass_sector,
    compute_cumulative_average_temperature,
    compute_cumulative_cdd,
    compute_cumulative_gdd,
    compute_cumulative_hdd,
    compute_daily_cdd,
    compute_daily_gdd,
    compute_daily_hdd,
    compute_daily_maximum_temperature,
    compute_daily_minimum_temperature,
    compute_degree_day_index,
    compute_ensemble_mean,
    compute_hourly_mean_temperature,
    compute_min_max_mean_temperature,
    compute_weather_index,
    convert_absolute_temperature,
    convert_atmospheric_pressure,
    convert_cdd_unit,
    convert_gdd_unit,
    convert_hdd_unit,
    convert_temperature_difference,
    convert_wind_speed,
    count_frost_days,
    create_atmospheric_pressure_observation,
    create_drought_observation,
    create_frost_observation,
    create_humidity_observation,
    create_maximum_temperature,
    create_mean_temperature,
    create_minimum_temperature,
    create_precipitation_observation,
    create_rainfall_observation,
    create_snowfall_observation,
    create_soil_moisture_observation,
    create_solar_irradiance_observation,
    create_temperature_observation,
    create_weather_forecast,
    create_wind_direction_observation,
    create_wind_speed_observation,
    ensure_no_unpermitted_forecast_mixing,
    is_settlement_grade,
    validate_forecast_observation,
    validate_temperature_bounds,
    validate_weather_observation,
)


def _utc(year: int, month: int, day: int, hour: int = 0) -> datetime:
    return datetime(year, month, day, hour, 0, tzinfo=timezone.utc)


def test_all_thirty_weather_modules_importable() -> None:
    modules = (
        "base",
        "types",
        "enums",
        "stations",
        "temperature",
        "minimum_temperature",
        "maximum_temperature",
        "mean_temperature",
        "precipitation",
        "rainfall",
        "snowfall",
        "wind_speed",
        "wind_direction",
        "solar_irradiance",
        "humidity",
        "atmospheric_pressure",
        "frost",
        "drought",
        "soil_moisture",
        "heating_degree_days",
        "cooling_degree_days",
        "growing_degree_days",
        "cumulative_temperature",
        "weather_indices",
        "forecasts",
        "station_substitution",
        "spatial_aggregation",
        "quality_flags",
        "validation",
    )
    base = "commodex.instruments.observables.weather"
    pkg = importlib.import_module(base)
    assert hasattr(pkg, "WeatherObservation")
    for mod in modules:
        imported = importlib.import_module(f"{base}.{mod}")
        assert imported is not None


def test_section_24_3_degree_days_and_affine_vs_difference_temperature_conversions() -> None:
    # Absolute temperature conversion (affine): 10 C = 50 F, 18 C = 64.4 F
    assert convert_absolute_temperature(Decimal("10"), TemperatureUnit.CELSIUS, TemperatureUnit.FAHRENHEIT) == Decimal("50")
    assert convert_absolute_temperature(Decimal("18"), TemperatureUnit.CELSIUS, TemperatureUnit.FAHRENHEIT) == Decimal("64.4")
    assert convert_absolute_temperature(Decimal("68"), TemperatureUnit.FAHRENHEIT, TemperatureUnit.CELSIUS) == Decimal("20")
    assert convert_absolute_temperature(Decimal("0"), TemperatureUnit.CELSIUS, TemperatureUnit.KELVIN) == Decimal("273.15")

    # Temperature difference / degree-day conversion (linear ONLY, NO +32 offset!)
    # 8 C difference = 14.4 F difference (NEVER 46.4 F!)
    assert convert_temperature_difference(Decimal("8"), TemperatureUnit.CELSIUS, TemperatureUnit.FAHRENHEIT) == Decimal("14.4")
    assert convert_hdd_unit(Decimal("8"), TemperatureUnit.CELSIUS, TemperatureUnit.FAHRENHEIT) == Decimal("14.4")
    assert convert_cdd_unit(Decimal("18"), TemperatureUnit.FAHRENHEIT, TemperatureUnit.CELSIUS) == Decimal("10")
    assert convert_gdd_unit(Decimal("10"), TemperatureUnit.CELSIUS, TemperatureUnit.FAHRENHEIT) == Decimal("18")

    # Exact Section 24.3 worked example: Daily ref 10°C, Base 18°C -> HDD = 8, CDD = 0
    t_min = create_minimum_temperature("TMIN-1", station_reference="STN-A", value=Decimal("6"), unit="C", observation_date=date(2026, 1, 15))
    t_max = create_maximum_temperature("TMAX-1", station_reference="STN-A", value=Decimal("14"), unit="C", observation_date=date(2026, 1, 15))
    t_mean = compute_min_max_mean_temperature(t_min, t_max, observation_id="TMEAN-1")
    assert t_mean.value == Decimal("10")
    assert validate_temperature_bounds(min_temp=t_min, mean_temp=t_mean, max_temp=t_max).is_valid

    hdd_day1 = compute_daily_hdd(
        t_mean,
        observation_id="HDD-1",
        base_temperature=Decimal("18"),
        base_unit=TemperatureUnit.CELSIUS,
        methodology=TemperatureMethodology.MIN_MAX_AVERAGE,
    )
    cdd_day1 = compute_daily_cdd(
        t_mean,
        observation_id="CDD-1",
        base_temperature=Decimal("18"),
        base_unit=TemperatureUnit.CELSIUS,
        methodology=TemperatureMethodology.MIN_MAX_AVERAGE,
    )
    assert hdd_day1.degree_days == Decimal("8")
    assert cdd_day1.degree_days == Decimal("0")

    # Hot day: 25°C, base 18°C -> HDD = 0, CDD = 7
    t_hot = create_mean_temperature("TMEAN-2", station_reference="STN-A", value=Decimal("25"), unit="C", observation_date=date(2026, 7, 15))
    hdd_day2 = compute_daily_hdd(
        t_hot,
        observation_id="HDD-2",
        base_temperature=Decimal("18"),
        base_unit=TemperatureUnit.CELSIUS,
        methodology=TemperatureMethodology.MIN_MAX_AVERAGE,
    )
    cdd_day2 = compute_daily_cdd(
        t_hot,
        observation_id="CDD-2",
        base_temperature=Decimal("18"),
        base_unit=TemperatureUnit.CELSIUS,
        methodology=TemperatureMethodology.MIN_MAX_AVERAGE,
    )
    assert hdd_day2.degree_days == Decimal("0")
    assert cdd_day2.degree_days == Decimal("7")

    # Growing Degree Days with upper cap: T=34°C, base=10°C, cap=30°C -> min(34, 30) - 10 = 20
    t_crop = create_mean_temperature("TMEAN-3", station_reference="STN-A", value=Decimal("34"), unit="C", observation_date=date(2026, 7, 16))
    gdd = compute_daily_gdd(
        t_crop,
        observation_id="GDD-1",
        base_temperature=Decimal("10"),
        base_unit=TemperatureUnit.CELSIUS,
        upper_cap_temperature=Decimal("30"),
        methodology=TemperatureMethodology.MIN_MAX_AVERAGE,
    )
    assert gdd.degree_days == Decimal("20")
    assert compute_cumulative_gdd((gdd,)) == Decimal("20")

    # Cumulative HDD converted to F uses pure 9/5 scaling: 8 HDD(C) -> 14.4 HDD(F)
    assert compute_cumulative_hdd((hdd_day1, hdd_day2), target_unit=TemperatureUnit.FAHRENHEIT) == Decimal("14.4")
    assert compute_cumulative_cdd((cdd_day1, cdd_day2)) == Decimal("7")

    # CAT and WeatherIndexObservation
    cat = compute_cumulative_average_temperature((t_mean, t_hot), observation_id="CAT-1", target_unit="C")
    assert cat.value == Decimal("35")

    hdd_idx = compute_degree_day_index(
        (hdd_day1, hdd_day2),
        index_id="IDX-HDD-1",
        index_kind=WeatherIndexKind.CUMULATIVE_HDD,
        period_start=date(2026, 1, 15),
        period_end=date(2026, 7, 15),
    )
    assert hdd_idx.value == Decimal("8")
    assert hdd_idx.contains_forecasts is False


def test_section_24_4_forecasts_separation_station_substitution_spatial_and_all_variables() -> None:
    # Reusable station registry
    stn_reg = WeatherStationRegistry()
    stn_reg.register(
        WeatherStationDefinition(
            station_id="STN-PRIMARY",
            name="Example Primary Airport",
            latitude=Decimal("51.4700"),
            longitude=Decimal("-0.4543"),
            elevation_m=Decimal("25"),
            icao_code="EGLL",
        )
    )
    stn_reg.register(
        WeatherStationDefinition(
            station_id="STN-BACKUP",
            name="Example Backup Station",
            latitude=Decimal("51.1537"),
            longitude=Decimal("-0.1821"),
            elevation_m=Decimal("62"),
        )
    )

    obs_reg = WeatherObservationRegistry()
    realised = create_mean_temperature(
        "OBS-REAL-1",
        station_reference="STN-PRIMARY",
        value=Decimal("10"),
        unit="C",
        observation_date=date(2026, 1, 20),
        quality_flags=(WeatherQualityFlag.VERIFIED,),
    )
    obs_reg.add(realised)
    assert is_settlement_grade(realised)
    assert validate_weather_observation(realised, station_registry=stn_reg, require_settlement_grade=True).is_valid

    # Forecast with all 7 required time/model dimensions
    fc_m1 = create_weather_forecast(
        "FC-M1",
        station_reference="STN-PRIMARY",
        variable=WeatherVariable.MEAN_TEMPERATURE,
        value=Decimal("8"),
        unit="C",
        issued_at=_utc(2026, 1, 19, 0),
        available_at=_utc(2026, 1, 19, 2),
        target_time=_utc(2026, 1, 21, 0),
        model_reference="NWP-GLOBAL-V1",
        forecast_type=ForecastType.ENSEMBLE_MEMBER,
        ensemble_member="member_01",
        forecast_revision=1,
    )
    fc_m2 = create_weather_forecast(
        "FC-M2",
        station_reference="STN-PRIMARY",
        variable=WeatherVariable.MEAN_TEMPERATURE,
        value=Decimal("12"),
        unit="C",
        issued_at=_utc(2026, 1, 19, 0),
        available_at=_utc(2026, 1, 19, 2),
        target_time=_utc(2026, 1, 21, 0),
        model_reference="NWP-GLOBAL-V1",
        forecast_type=ForecastType.ENSEMBLE_MEMBER,
        ensemble_member="member_02",
        forecast_revision=1,
    )
    assert fc_m1.horizon_hours == Decimal("48")
    assert validate_forecast_observation(fc_m1).is_valid
    ens_mean = compute_ensemble_mean((fc_m1, fc_m2), forecast_id="FC-MEAN")
    assert ens_mean.value == Decimal("10")

    fc_obs = ens_mean.to_weather_observation()
    assert fc_obs.is_forecast is True
    assert not is_settlement_grade(fc_obs)

    # Mixing realised + forecast in settlement calculations is blocked unless expressly permitted
    with pytest.raises(ValueError, match="allow_forecasts=True"):
        ensure_no_unpermitted_forecast_mixing((realised, fc_obs))
    with pytest.raises(ValueError, match="allow_forecasts=True"):
        compute_daily_hdd(
            fc_obs,
            observation_id="HDD-FC",
            base_temperature=Decimal("18"),
            base_unit="C",
            methodology=TemperatureMethodology.MIN_MAX_AVERAGE,
        )
    # Expressly permitting forecasts succeeds and preserves is_forecast=True
    hdd_fc = compute_daily_hdd(
        fc_obs,
        observation_id="HDD-FC",
        base_temperature=Decimal("18"),
        base_unit="C",
        methodology=TemperatureMethodology.MIN_MAX_AVERAGE,
        allow_forecasts=True,
    )
    assert hdd_fc.is_forecast is True
    assert hdd_fc.degree_days == Decimal("8")

    # Station substitution with bias adjustment and provenance
    backup_obs = create_mean_temperature(
        "OBS-BK-1",
        station_reference="STN-BACKUP",
        value=Decimal("9.5"),
        unit="C",
        observation_date=date(2026, 1, 21),
    )
    rule = StationSubstitutionRule(
        rule_id="SUB-RULE-1",
        primary_station_id="STN-PRIMARY",
        backup_station_id="STN-BACKUP",
        additive_offset=Decimal("0.5"),
    )
    sub_rec = apply_station_substitution(
        backup_obs,
        rule=rule,
        observation_id="OBS-SUB-1",
        reason=StationSubstitutionReason.PRIMARY_SENSOR_FAULT,
    )
    assert sub_rec.substituted_observation.station_reference == "STN-PRIMARY"
    assert sub_rec.substituted_observation.value == Decimal("10.0")
    assert WeatherQualityFlag.SUBSTITUTED_STATION in sub_rec.substituted_observation.quality_flags

    # Spatial aggregation across weighted stations
    agg = aggregate_stations(
        (realised, backup_obs),
        observation_id="AGG-1",
        region_reference="REGION-SOUTH",
        weights=(
            StationWeight(station_id="STN-PRIMARY", weight=Decimal("0.6")),
            StationWeight(station_id="STN-BACKUP", weight=Decimal("0.4")),
        ),
        method=SpatialAggregationMethod.POPULATION_WEIGHTED,
    )
    assert agg.aggregated_observation.value == Decimal("9.8")

    # Remaining meteorological variable modules coverage
    h1 = create_temperature_observation("H1", station_reference="STN-PRIMARY", value=Decimal("4"), unit="C")
    h2 = create_temperature_observation("H2", station_reference="STN-PRIMARY", value=Decimal("12"), unit="C")
    assert compute_daily_minimum_temperature((h1, h2), observation_id="DMIN", observation_date=date(2026, 1, 20)).value == Decimal("4")
    assert compute_daily_maximum_temperature((h1, h2), observation_id="DMAX", observation_date=date(2026, 1, 20)).value == Decimal("12")
    assert compute_hourly_mean_temperature((h1, h2), observation_id="DHM", observation_date=date(2026, 1, 20)).value == Decimal("8")

    p1 = create_precipitation_observation("P1", station_reference="STN-PRIMARY", value=Decimal("10"), unit="mm")
    p2 = create_rainfall_observation("R1", station_reference="STN-PRIMARY", value=Decimal("1"), unit="in")
    s1 = create_snowfall_observation("S1", station_reference="STN-PRIMARY", value=Decimal("15"), unit="cm")
    assert accumulate_precipitation((p1, p2), target_unit="mm") == Decimal("35.4")
    assert accumulate_rainfall((p2,), target_unit="mm") == Decimal("25.4")
    assert accumulate_snowfall((s1,), target_unit="cm") == Decimal("15")

    ws = create_wind_speed_observation("WS1", station_reference="STN-PRIMARY", value=Decimal("10"), unit=WindSpeedUnit.METRES_PER_SECOND, measurement_height_m=Decimal("100"))
    assert convert_wind_speed(ws.value, WindSpeedUnit.METRES_PER_SECOND, WindSpeedUnit.KILOMETRES_PER_HOUR) == Decimal("36")
    wd = create_wind_direction_observation("WD1", station_reference="STN-PRIMARY", degrees=Decimal("225"))
    assert compass_sector(wd.value) == "SW"

    sol = create_solar_irradiance_observation("SOL1", station_reference="STN-PRIMARY", value=Decimal("650"), component=IrradianceComponent.GHI)
    hum = create_humidity_observation("HUM1", station_reference="STN-PRIMARY", value=Decimal("72"))
    prs = create_atmospheric_pressure_observation("PRS1", station_reference="STN-PRIMARY", value=Decimal("1013.25"), unit=PressureUnit.HECTOPASCAL)
    assert convert_atmospheric_pressure(prs.value, PressureUnit.HECTOPASCAL, PressureUnit.PASCAL) == Decimal("101325.00")
    assert sol.value == Decimal("650")
    assert hum.value == Decimal("72")

    frost = create_frost_observation("FR1", station_reference="STN-PRIMARY", frost_hours=Decimal("5"))
    assert frost.value == Decimal("5")
    t_subzero = create_minimum_temperature("TSZ", station_reference="STN-PRIMARY", value=Decimal("-2"), unit="C")
    assert count_frost_days((t_subzero, h1), frost_threshold=Decimal("0")) == 1

    drought = create_drought_observation("DR1", station_reference="STN-PRIMARY", value=Decimal("-1.8"), index_kind=DroughtIndexKind.SPI, timescale_months=3)
    soil = create_soil_moisture_observation("SM1", station_reference="STN-PRIMARY", value=Decimal("0.28"), depth_cm=Decimal("10"))
    assert drought.value == Decimal("-1.8")
    assert soil.value == Decimal("0.28")

    rain_idx = compute_weather_index(
        (p1, p2),
        index_id="IDX-RAIN",
        index_kind=WeatherIndexKind.CUMULATIVE_PRECIPITATION,
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 31),
        target_unit="mm",
    )
    assert rain_idx.value == Decimal("35.4")
