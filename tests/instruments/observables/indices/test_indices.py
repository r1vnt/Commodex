"""Tests for Section 10 index observables (`commodex.instruments.observables.indices`)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import importlib

import pytest

from commodex.core.conventions.types import EffectivePeriod
from commodex.instruments.observables.enums import ObservationOrigin, ObservationStatus
from commodex.instruments.observables.indices import (
    IndexCategory,
    IndexConstituent,
    IndexCurrencyTreatment,
    IndexDefinition,
    IndexDefinitionRegistry,
    IndexOriginKind,
    IndexReturnType,
    IndexRevisionInfo,
    IndexWeightingMethod,
    calculate_internal_weighted_index,
    compute_index_return,
    compute_period_returns,
    constituent_weight_map,
    create_commodity_index_observation,
    create_constituent_schedule,
    create_economic_index_observation,
    create_excess_return_index_observation,
    create_freight_index_observation,
    create_index_methodology,
    create_inflation_index_observation,
    create_internally_calculated_index_level,
    create_price_index_observation,
    create_production_index_observation,
    create_provider_observed_index_level,
    create_sector_index_observation,
    create_total_return_index_observation,
    create_volatility_index_observation,
    create_weather_index_observation,
    ensure_provider_observed_index,
    index_methodology_changed,
    is_index_methodology_effective,
    rebase_index_level,
    rebase_index_series,
    validate_constituent_schedule,
    validate_index_definition,
    validate_index_observation,
)

INDEX_MODULES = (
    "__init__",
    "base",
    "types",
    "price_index",
    "commodity_index",
    "excess_return",
    "total_return",
    "sector_index",
    "freight_index",
    "weather_index",
    "economic_index",
    "volatility_index",
    "production_index",
    "inflation_index",
    "index_level",
    "index_return",
    "rebasing",
    "constituents",
    "methodology",
    "validation",
)


def test_all_twenty_index_modules_importable() -> None:
    for mod in INDEX_MODULES:
        target = (
            "commodex.instruments.observables.indices"
            if mod == "__init__"
            else f"commodex.instruments.observables.indices.{mod}"
        )
        assert importlib.import_module(target) is not None


def test_all_section_10_1_index_categories_and_section_10_2_attributes() -> None:
    d = date(2027, 4, 15)
    pub = datetime(2027, 4, 15, 21, 0, tzinfo=timezone.utc)
    rev = IndexRevisionInfo(
        revision_number=1,
        is_revised=True,
        revised_at=datetime(2027, 4, 16, 8, 0, tzinfo=timezone.utc),
        prior_level=Decimal("104.20"),
        reason="Official administrator restatement",
    )

    spot = create_price_index_observation(
        "IDX.COMMODITY.SPOT.A",
        methodology_version="2.1.0",
        reference_date=d,
        level=Decimal("104.25"),
        base_period="2015-01-01",
        base_value=Decimal("100"),
        published_at=pub,
        currency="USD",
        currency_treatment=IndexCurrencyTreatment.UNHEDGED,
        provider_id="PROV_IDX",
        revision_info=rev,
        status=ObservationStatus.CORRECTED,
    )
    assert spot.index_id == "IDX.COMMODITY.SPOT.A"
    assert spot.methodology_version == "2.1.0"
    assert spot.reference_date == d
    assert spot.level == Decimal("104.25")
    assert spot.base_period == "2015-01-01"
    assert spot.base_value == Decimal("100")
    assert spot.published_at == pub
    assert spot.currency_treatment is IndexCurrencyTreatment.UNHEDGED
    assert spot.origin is ObservationOrigin.OBSERVED
    assert spot.origin_kind is IndexOriginKind.PROVIDER_OBSERVED
    assert spot.revision_info.revision_number == 1
    assert spot.revision_info.prior_level == Decimal("104.20")

    comm = create_commodity_index_observation(
        "IDX.BROAD.A", methodology_version="1.0", reference_date=d, level=Decimal("250.5")
    )
    er = create_excess_return_index_observation(
        "IDX.BROAD.ER", methodology_version="1.0", reference_date=d, level=Decimal("180.1")
    )
    tr = create_total_return_index_observation(
        "IDX.BROAD.TR",
        methodology_version="1.0",
        reference_date=d,
        level=Decimal("210.4"),
        collateral_rate_reference="RATE.TBILL_3M",
    )
    sec = create_sector_index_observation(
        "IDX.ENERGY.A", sector="energy", methodology_version="1.0", reference_date=d, level=Decimal("140.0")
    )
    frt = create_freight_index_observation(
        "IDX.FREIGHT.DRY",
        methodology_version="1.0",
        reference_date=d,
        level=Decimal("1620"),
        vessel_class="capesize",
    )
    wx = create_weather_index_observation(
        "IDX.WX.HDD.CITY_A",
        methodology_version="1.0",
        reference_date=d,
        level=Decimal("14.5"),
        metric_kind="hdd",
        station_id="STN_001",
        unit="degC_day",
    )
    inf = create_inflation_index_observation(
        "IDX.CPI.REGION_A",
        methodology_version="2020.1",
        reference_date=d,
        level=Decimal("128.4"),
        region="US",
        reference_lag_months=3,
    )
    econ = create_economic_index_observation(
        "IDX.ECON.PMI",
        methodology_version="1.0",
        reference_date=d,
        level=Decimal("51.8"),
        region="EU",
    )
    prod = create_production_index_observation(
        "IDX.PROD.INDUSTRIAL",
        methodology_version="1.0",
        reference_date=d,
        level=Decimal("103.2"),
        sector="metals",
    )
    vol = create_volatility_index_observation(
        "IDX.VOL.CRUDE.30D",
        methodology_version="1.0",
        reference_date=d,
        level=Decimal("31.45"),
        horizon_days=30,
    )

    assert comm.category is IndexCategory.COMMODITY
    assert er.category is IndexCategory.EXCESS_RETURN and er.return_type is IndexReturnType.EXCESS_RETURN
    assert tr.category is IndexCategory.TOTAL_RETURN and tr.metadata["collateral_rate_reference"] == "RATE.TBILL_3M"
    assert sec.category is IndexCategory.SECTOR and sec.sector == "energy"
    assert frt.category is IndexCategory.FREIGHT and frt.metadata["vessel_class"] == "capesize"
    assert wx.category is IndexCategory.WEATHER and wx.currency_treatment is IndexCurrencyTreatment.DIMENSIONLESS
    assert inf.category is IndexCategory.INFLATION and inf.metadata["reference_lag_months"] == 3
    assert econ.category is IndexCategory.ECONOMIC
    assert prod.category is IndexCategory.PRODUCTION
    assert vol.category is IndexCategory.VOLATILITY and vol.return_type is IndexReturnType.VOLATILITY


def test_critical_distinction_provider_observed_vs_internally_calculated_and_non_reconstruction() -> None:
    d = date(2027, 4, 15)
    ep = EffectivePeriod(start=date(2027, 1, 1), end=date(2027, 12, 31))
    meth = create_index_methodology(
        "METH.BASKET.EQ",
        version="1.0.0",
        weighting_method=IndexWeightingMethod.EQUAL_WEIGHTED,
        base_period="2027-01-01",
        base_value=Decimal("100"),
        effective_period=ep,
    )
    meth_v2 = create_index_methodology(
        "METH.BASKET.EQ",
        version="2.0.0",
        weighting_method=IndexWeightingMethod.LIQUIDITY_WEIGHTED,
        base_period="2027-01-01",
        base_value=Decimal("100"),
    )
    assert is_index_methodology_effective(meth, d) is True
    assert index_methodology_changed(meth, meth_v2) is True

    provider_defn = IndexDefinition(
        index_id="IDX.EXTERNAL.COMMODITY",
        category=IndexCategory.COMMODITY,
        administrator="EXTERNAL_ADMIN",
        provider_id="FEED_X",
        methodology_version="1.0.0",
        base_period="2027-01-01",
        base_value=Decimal("100"),
        currency="USD",
        origin_kind=IndexOriginKind.PROVIDER_OBSERVED,
        methodology=meth,
        effective_period=ep,
    )
    internal_defn = IndexDefinition(
        index_id="IDX.INTERNAL.BASKET",
        category=IndexCategory.COMMODITY,
        administrator="INTERNAL_DESK",
        provider_id="INTERNAL",
        methodology_version="1.0.0",
        base_period="2027-01-01",
        base_value=Decimal("100"),
        currency="USD",
        origin_kind=IndexOriginKind.INTERNALLY_CALCULATED,
        methodology=meth,
        effective_period=ep,
    )

    ext_schedule = create_constituent_schedule(
        "IDX.EXTERNAL.COMMODITY",
        effective_period=ep,
        constituents=(
            IndexConstituent(constituent_id="CRUDE", observable_id="PRICE.CRUDE", weight=Decimal("0.6")),
            IndexConstituent(constituent_id="GAS", observable_id="PRICE.GAS", weight=Decimal("0.4")),
        ),
    )
    assert validate_constituent_schedule(ext_schedule).is_valid is True
    assert constituent_weight_map(ext_schedule) == {"CRUDE": Decimal("0.6"), "GAS": Decimal("0.4")}

    # Must refuse to reconstruct a provider-observed index from constituent prices!
    with pytest.raises(ValueError, match="Refusing to reconstruct provider-observed index"):
        calculate_internal_weighted_index(
            provider_defn,
            ext_schedule,
            reference_date=d,
            constituent_values={"CRUDE": Decimal("80"), "GAS": Decimal("30")},
        )

    # Explicitly internally calculated index IS allowed and clearly marked INTERNALLY_CALCULATED
    int_schedule = create_constituent_schedule(
        "IDX.INTERNAL.BASKET",
        effective_period=ep,
        constituents=(
            IndexConstituent(constituent_id="CRUDE", observable_id="PRICE.CRUDE", weight=Decimal("0.6")),
            IndexConstituent(constituent_id="GAS", observable_id="PRICE.GAS", weight=Decimal("0.4")),
        ),
    )
    calc_obs = calculate_internal_weighted_index(
        internal_defn,
        int_schedule,
        reference_date=d,
        constituent_values={"CRUDE": Decimal("80"), "GAS": Decimal("30")},
    )
    assert calc_obs.level == Decimal("60.0")
    assert calc_obs.is_internally_calculated is True
    assert calc_obs.is_provider_observed is False

    # Provider-observed guard rejects internally calculated levels
    with pytest.raises(ValueError, match="cannot substitute for a provider-observed level"):
        ensure_provider_observed_index(calc_obs)

    val_non_prov = validate_index_observation(calc_obs, require_provider_observed=True)
    assert val_non_prov.is_valid is False
    assert "NON_PROVIDER_OBSERVED_INDEX" in val_non_prov.error_codes

    prov_obs = create_provider_observed_index_level(
        "IDX.EXTERNAL.COMMODITY",
        methodology_version="1.0.0",
        reference_date=d,
        level=Decimal("105.50"),
        provider_id="FEED_X",
        base_period="2027-01-01",
        base_value=Decimal("100"),
        currency="USD",
        published_at=datetime(2027, 4, 15, 22, 0, tzinfo=timezone.utc),
    )
    assert ensure_provider_observed_index(prov_obs) is prov_obs
    assert (
        validate_index_observation(
            prov_obs,
            definition=provider_defn,
            require_provider_observed=True,
            require_base_metadata=True,
            require_publication_timestamp=True,
        ).is_valid
        is True
    )


def test_returns_rebasing_and_external_registry_socket() -> None:
    d0 = date(2027, 1, 1)
    d1 = date(2027, 2, 1)
    d2 = date(2027, 3, 1)

    o0 = create_provider_observed_index_level(
        "IDX.CPI.A",
        methodology_version="1.0",
        reference_date=d0,
        level=Decimal("200"),
        provider_id="STAT_OFFICE",
        base_period="2000=100",
        base_value=Decimal("100"),
        currency_treatment=IndexCurrencyTreatment.DIMENSIONLESS,
    )
    o1 = create_provider_observed_index_level(
        "IDX.CPI.A",
        methodology_version="1.0",
        reference_date=d1,
        level=Decimal("210"),
        provider_id="STAT_OFFICE",
        base_period="2000=100",
        base_value=Decimal("100"),
        currency_treatment=IndexCurrencyTreatment.DIMENSIONLESS,
    )
    o2 = create_provider_observed_index_level(
        "IDX.CPI.A",
        methodology_version="1.0",
        reference_date=d2,
        level=Decimal("220.5"),
        provider_id="STAT_OFFICE",
        base_period="2000=100",
        base_value=Decimal("100"),
        currency_treatment=IndexCurrencyTreatment.DIMENSIONLESS,
    )

    ret = compute_index_return(o0, o1)
    assert ret.simple_return == Decimal("0.05")
    assert ret.ratio == Decimal("1.05")

    period_rets = compute_period_returns((o0, o1, o2))
    assert len(period_rets) == 2
    assert period_rets[0].simple_return == Decimal("0.05")
    assert period_rets[1].simple_return == Decimal("0.05")

    # Rebasing produces REBASED_DERIVED with preserved provenance and refuses silent mixing
    rebased = rebase_index_level(
        o1,
        anchor_date=d0,
        anchor_level=o0.level,
        target_base_period="2027-01-01=100",
        target_base_value=Decimal("100"),
    )
    assert rebased.rebased_observation.level == Decimal("105")
    assert rebased.rebased_observation.origin_kind is IndexOriginKind.REBASED_DERIVED
    assert rebased.rebased_observation.metadata["original_base_period"] == "2000=100"

    with pytest.raises(ValueError, match="Base period/value mismatch"):
        compute_index_return(o0, rebased.rebased_observation)

    rebased_series = rebase_index_series((o0, o1, o2), anchor_date=d0, target_base_value=Decimal("100"))
    assert [r.rebased_observation.level for r in rebased_series] == [
        Decimal("100"),
        Decimal("105"),
        Decimal("110.25"),
    ]

    # Registry is empty by default and supports registering custom definitions
    reg = IndexDefinitionRegistry()
    assert reg.list_definitions() == ()
    defn = IndexDefinition(
        index_id="IDX.CPI.A",
        category=IndexCategory.INFLATION,
        administrator="STAT_OFFICE",
        provider_id="STAT_OFFICE",
        methodology_version="1.0",
        base_period="2000=100",
        base_value=Decimal("100"),
        currency_treatment=IndexCurrencyTreatment.DIMENSIONLESS,
    )
    assert validate_index_definition(defn, require_base_specification=True).is_valid is True
    reg.register(defn)
    assert reg.get("IDX.CPI.A") == defn
    assert len(reg.list_definitions(category=IndexCategory.INFLATION)) == 1

    # Internally calculated helper works cleanly
    ic = create_internally_calculated_index_level(
        "IDX.CUSTOM.CALC",
        methodology_version="1.0",
        reference_date=d0,
        level=Decimal("100"),
    )
    assert ic.is_internally_calculated is True
