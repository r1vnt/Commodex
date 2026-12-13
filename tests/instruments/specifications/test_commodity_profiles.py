"""Unit tests for commodex.instruments.specifications.commodity_profiles (Sections 17.1–17.2)."""

from __future__ import annotations

import pytest

from commodex.instruments.specifications.commodity_profiles import (
    ALL_COMMODITY_PROFILES,
    CommodityProfile,
    CommodityProfileRegistry,
    ProfileAttributeRequirement,
    get_commodity_profile,
    list_commodity_profiles,
)
from commodex.instruments.specifications.enums import (
    CommoditySector,
    InstrumentType,
    MarketType,
    SettlementType,
)
from commodex.instruments.specifications.pricing import (
    FloatingPriceSpecification,
    PricingMethod,
    PricingPeriodAnchor,
    PricingPeriodSpecification,
    PricingSpecification,
)


def test_all_42_profiles_registered_and_discoverable() -> None:
    assert len(ALL_COMMODITY_PROFILES) == 42
    assert len(list_commodity_profiles()) == 42

    expected_families = {
        # Energy (10)
        "crude_oil", "refined_products", "natural_gas", "lng", "lpg",
        "power", "coal", "hydrogen", "biofuels", "nuclear",
        # Metals (8)
        "base_metals", "precious_metals", "ferrous_metals", "minor_metals",
        "concentrates", "critical_minerals", "rare_earths", "scrap",
        # Agriculture (8)
        "grains", "oilseeds", "pulses", "softs",
        "livestock", "dairy", "fertilisers", "wool",
        # Environmental (4)
        "carbon_allowances", "carbon_offsets",
        "renewable_certificates", "renewable_fuel_credits",
        # Freight (5)
        "dry_bulk", "tankers", "containers", "lng_shipping", "lpg_shipping",
        # Other (7)
        "chemicals", "petrochemicals", "forestry", "weather",
        "water", "seafood", "gemstones",
    }
    assert {p.commodity_family for p in ALL_COMMODITY_PROFILES} == expected_families

    for fam in expected_families:
        prof = get_commodity_profile(fam)
        assert get_commodity_profile(prof.profile_id) is prof


def test_copper_physical_vs_cash_swap_contextual_validation() -> None:
    # Section 17.2 key requirement:
    # A physically delivered copper instrument needs different quality information
    # from a cash-settled copper index swap.
    copper_profile = get_commodity_profile("base_metals")

    # 1. Cash-settled copper index swap: skips purity/shape/approved_brands/warrants, requires benchmark_id
    swap_pricing = PricingSpecification(
        pricing_method=PricingMethod.FLOATING_PRICE,
        currency="USD",
        quotation_unit="tonne",
        floating=FloatingPriceSpecification(
            benchmark_id="CUSTOM.CU.CASH",
            fixing_period=PricingPeriodSpecification(anchor=PricingPeriodAnchor.CONTRACT_MONTH),
        ),
    )
    copper_swap = copper_profile.compose_template(
        specification_id="CUSTOM.CU.SWAP.1",
        version="1.0.0",
        product_id="CU_SWAP",
        commodity_id="COPPER",
        name="Custom Copper Cash Index Swap",
        instrument_type=InstrumentType.SWAP,
        settlement_type=SettlementType.CASH,
        market_type=MarketType.OTC,
        quotation={"currency": "USD", "unit": "tonne"},
        quantity={"lot_size": 25, "unit": "tonne"},
        lifecycle={"expiry": "monthly"},
        pricing=swap_pricing,
        settlement={"settlement_type": "cash"},
    )
    res_swap = copper_profile.validate_specification(copper_swap, settlement_type=SettlementType.CASH)
    assert res_swap.is_valid is True
    assert "benchmark_id" in res_swap.checked_attributes
    assert {"purity", "shape", "approved_brands", "lot_size", "warrants"}.issubset(set(res_swap.skipped_attributes))

    # 2. Physically delivered copper future: missing physical shape/brands/warrants rejected
    with pytest.raises(ValueError, match="requires attribute 'shape'.*requires attribute 'warrants'"):
        copper_profile.compose_template(
            specification_id="CUSTOM.CU.PHYS.BAD",
            version="1.0.0",
            product_id="CU_FUT",
            commodity_id="COPPER",
            name="Custom Physical Copper Future (Incomplete)",
            instrument_type=InstrumentType.FUTURE,
            settlement_type=SettlementType.PHYSICAL,
            market_type=MarketType.EXCHANGE,
            quotation={"currency": "USD", "unit": "tonne"},
            lifecycle={"expiry": "monthly"},
            settlement={"settlement_type": "physical"},
            delivery={"delivery_location": "ROTTERDAM"},
            quality={"grade": "Grade A"},
            quantity={"lot_size": 25},
        )

    # Valid physically delivered copper future passes with all 5 physical attributes
    copper_phys = copper_profile.compose_template(
        specification_id="CUSTOM.CU.PHYS.OK",
        version="1.0.0",
        product_id="CU_FUT",
        commodity_id="COPPER",
        name="Custom Physical Copper Future",
        instrument_type=InstrumentType.FUTURE,
        settlement_type=SettlementType.PHYSICAL,
        market_type=MarketType.EXCHANGE,
        quotation={"currency": "USD", "unit": "tonne"},
        lifecycle={"expiry": "monthly"},
        settlement={"settlement_type": "physical"},
        delivery={"warrants": "warehouse_warrant", "location": "ROTTERDAM"},
        quality={"purity": "99.9935%", "shape": "cathode", "approved_brands": ("BRAND_A",)},
        quantity={"lot_size": "25 tonne"},
    )
    res_phys = copper_profile.validate_specification(copper_phys, settlement_type=SettlementType.PHYSICAL)
    assert res_phys.is_valid is True
    assert {"purity", "shape", "approved_brands", "lot_size", "warrants"}.issubset(set(res_phys.checked_attributes))


def test_sector_specific_attributes_weather_and_custom_profile_registration() -> None:
    # Verify Section 17.2 required attribute names on representative sector profiles
    assert {"grade", "api_gravity", "sulphur", "location", "delivery_mechanism"}.issubset(
        {a.name for a in get_commodity_profile("crude_oil").attributes}
    )
    assert {"hub", "rate", "gas_day", "calorific_basis", "flow_profile"}.issubset(
        {a.name for a in get_commodity_profile("natural_gas").attributes}
    )
    assert {"cargo_quantity", "energy_basis", "composition", "terminal"}.issubset(
        {a.name for a in get_commodity_profile("lng").attributes}
    )
    assert {"bidding_zone", "mw_rate", "delivery_profile", "interval_duration"}.issubset(
        {a.name for a in get_commodity_profile("power").attributes}
    )
    assert {"calorific_basis", "moisture", "ash", "sulphur"}.issubset(
        {a.name for a in get_commodity_profile("coal").attributes}
    )
    assert {"payable_metal", "assay", "moisture", "impurity_adjustments"}.issubset(
        {a.name for a in get_commodity_profile("concentrates").attributes}
    )
    assert {"grade", "origin", "bushel_or_mass_basis", "delivery_eligibility"}.issubset(
        {a.name for a in get_commodity_profile("grains").attributes}
    )
    assert {"origin", "quality_classification", "approved_delivery_points"}.issubset(
        {a.name for a in get_commodity_profile("softs").attributes}
    )
    assert {"weight_basis", "grade", "delivery_or_index_reference"}.issubset(
        {a.name for a in get_commodity_profile("livestock").attributes}
    )
    assert {"product_form", "composition", "measurement_basis"}.issubset(
        {a.name for a in get_commodity_profile("dairy").attributes}
    )
    assert {"scheme", "vintage", "eligibility", "registry"}.issubset(
        {a.name for a in get_commodity_profile("carbon_allowances").attributes}
    )
    assert {"vessel_class", "route", "charter_basis"}.issubset(
        {a.name for a in get_commodity_profile("dry_bulk").attributes}
    )
    assert {"station", "observation_index", "period", "index_multiplier"}.issubset(
        {a.name for a in get_commodity_profile("weather").attributes}
    )
    assert {"entitlement_type", "location", "delivery_or_allocation"}.issubset(
        {a.name for a in get_commodity_profile("water").attributes}
    )
    assert {"material_form", "assay", "quantity_or_service_basis"}.issubset(
        {a.name for a in get_commodity_profile("nuclear").attributes}
    )

    # Weather profile rejects physical settlement and validates cash HDD swap
    weather = get_commodity_profile("weather")
    hdd = weather.compose_template(
        specification_id="CUSTOM.WX.HDD",
        version="1.0.0",
        product_id="WX_HDD",
        commodity_id="WEATHER_TEMP",
        name="Custom London HDD Swap",
        instrument_type=InstrumentType.SWAP,
        settlement_type=SettlementType.CASH,
        market_type=MarketType.OTC,
        quotation={"currency": "USD", "unit": "index_point"},
        settlement={"settlement_type": "cash"},
        lifecycle={"observation_period": "2027-01"},
        underlying={"station": "EGLL", "observation_index": "HDD"},
        pricing={"period": "2027-01"},
        quantity={"index_multiplier": 20},
    )
    assert hdd.commodity_sector is CommoditySector.WEATHER
    bad_wx = weather.validate_specification(hdd, settlement_type=SettlementType.PHYSICAL, raise_on_error=False)
    assert bad_wx.is_valid is False

    # User-defined custom profile registered cleanly in an isolated registry
    custom_reg = CommodityProfileRegistry()
    custom_prof = CommodityProfile(
        profile_id="CUSTOM.SILICON",
        commodity_family="polysilicon",
        sector=CommoditySector.CRITICAL_MINERALS,
        description="User-defined solar polysilicon schema",
        attributes=(
            ProfileAttributeRequirement(name="n_type_purity", description="Electronic/solar purity", always_required=True),
        ),
        typical_quantity_units=("kg", "tonne"),
    )
    custom_reg.register(custom_prof)
    assert custom_reg.get("polysilicon") is custom_prof
