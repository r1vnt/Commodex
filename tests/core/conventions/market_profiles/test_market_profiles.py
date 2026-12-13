import pytest

from commodex.core.conventions import market_profiles
from commodex.core.conventions.delivery import (
    DeliveryConvention,
    DeliveryLocation,
    DeliveryMechanismConvention,
    LocationType,
)
from commodex.core.conventions.market_profiles import (
    CapabilitySupport,
    DEFAULT_MARKET_PROFILE_REGISTRY,
    MarketConventionProfile,
    MarketProfileRegistry,
    MarketSector,
    agriculture,
    energy,
    environmental,
    metals,
    other,
)
from commodex.core.conventions.payment import (
    PaymentConvention,
    PaymentTermType,
    default_payment_terms,
)
from commodex.core.conventions.pricing import PricingConvention, PricingMethod
from commodex.core.conventions.quality import (
    CommodityQualitySector,
    QualityConvention,
    get_commodity_quality_profile,
)
from commodex.core.conventions.quantity import (
    MeasurementBasisConvention,
    QuantityBasis,
    QuantityConvention,
)
from commodex.core.conventions.quotation import QuotationPreset, default_quotation_convention
from commodex.core.conventions.settlement import (
    PhysicalDeliveryMechanism,
    SettlementConvention,
    SettlementMethod,
)


def test_illustrative_custom_natural_gas_profile_construction():
    gas_specs = tuple(
        t.to_specification()
        for t in get_commodity_quality_profile(CommodityQualitySector.NATURAL_GAS).attributes
    )
    profile = MarketConventionProfile(
        profile_id="CUSTOM.GAS.PHYSICAL",
        commodity_id="NATURAL_GAS",
        sector=MarketSector.ENERGY,
        day_count_convention="FLOW_DAYS",
        quotation_convention=default_quotation_convention(
            QuotationPreset.USD_PER_MMBTU, convention_id="CUSTOM.GAS.QUOTATION"
        ),
        settlement_convention=SettlementConvention(
            convention_id="CUSTOM.GAS.SETTLEMENT",
            version="1",
            method=SettlementMethod.HYBRID,
            calendar_id="USNY",
        ),
        delivery_convention=DeliveryConvention(
            convention_id="CUSTOM.GAS.DELIVERY",
            version="1",
            mechanism=DeliveryMechanismConvention(
                mechanism=PhysicalDeliveryMechanism.PIPELINE_DELIVERY
            ),
            location=DeliveryLocation(location_id="HENRY_HUB", location_type=LocationType.HUB),
        ),
        quantity_convention=QuantityConvention(
            convention_id="CUSTOM.GAS.QUANTITY",
            version="1",
            quantity_unit="MMBtu",
            measurement_basis=MeasurementBasisConvention(
                basis=QuantityBasis.ENERGY_EQUIVALENT, quantity_unit="MMBtu"
            ),
        ),
        quality_convention=QualityConvention(
            convention_id="CUSTOM.GAS.QUALITY",
            version="1",
            commodity_id="NATURAL_GAS",
            specifications=gas_specs,
            sector=CommodityQualitySector.NATURAL_GAS,
        ),
        pricing_convention=PricingConvention(
            convention_id="CUSTOM.GAS.PRICING",
            version="1",
            method=PricingMethod.AVERAGE_PRICE,
            currency="USD",
            price_unit="MMBtu",
        ),
        payment_convention=PaymentConvention(
            convention_id="CUSTOM.GAS.PAYMENT",
            version="1",
            payment_terms=default_payment_terms(PaymentTermType.END_OF_MONTH, calendar_id="USNY"),
        ),
        trading_calendar_id="ICE_ENDEX",
        delivery_calendar_id="GAS_FLOW_DAILY",
        settlement_calendar_id="USNY",
    )
    assert profile.profile_id == "CUSTOM.GAS.PHYSICAL"
    assert profile.commodity_id == "NATURAL_GAS"
    assert profile.day_count_convention == "FLOW_DAYS"
    assert profile.trading_calendar_id == "ICE_ENDEX"
    assert profile.delivery_calendar_id == "GAS_FLOW_DAILY"
    assert profile.settlement_calendar_id == "USNY"


def test_default_registry_covers_all_five_sectors_and_33_templates():
    assert len(DEFAULT_MARKET_PROFILE_REGISTRY) == 33
    assert len(DEFAULT_MARKET_PROFILE_REGISTRY.list_profiles(sector=MarketSector.ENERGY)) == 8
    assert len(DEFAULT_MARKET_PROFILE_REGISTRY.list_profiles(sector=MarketSector.METALS)) == 7
    assert len(DEFAULT_MARKET_PROFILE_REGISTRY.list_profiles(sector=MarketSector.AGRICULTURE)) == 7
    assert len(DEFAULT_MARKET_PROFILE_REGISTRY.list_profiles(sector=MarketSector.ENVIRONMENTAL)) == 4
    assert len(DEFAULT_MARKET_PROFILE_REGISTRY.list_profiles(sector=MarketSector.OTHER)) == 7

    # Spot-check Section 15.2 capability matrix semantics
    power = DEFAULT_MARKET_PROFILE_REGISTRY.get("TEMPLATE.ENERGY.POWER")
    assert power.quality_convention is None
    assert power.capabilities is not None
    assert power.capabilities.quality is CapabilitySupport.NOT_APPLICABLE
    assert power.capabilities.flow_count is CapabilitySupport.SUPPORTED

    weather = DEFAULT_MARKET_PROFILE_REGISTRY.get("TEMPLATE.OTHER.WEATHER")
    assert weather.delivery_convention is None
    assert weather.capabilities is not None
    assert weather.capabilities.physical is CapabilitySupport.NOT_APPLICABLE
    assert weather.capabilities.flow_count is CapabilitySupport.OBSERVATION

    carbon = DEFAULT_MARKET_PROFILE_REGISTRY.get("TEMPLATE.ENVIRONMENTAL.CARBON")
    assert carbon.capabilities is not None
    assert carbon.capabilities.physical is CapabilitySupport.TRANSFER
    assert carbon.capabilities.quality is CapabilitySupport.ELIGIBILITY

    freight = DEFAULT_MARKET_PROFILE_REGISTRY.get("TEMPLATE.OTHER.FREIGHT")
    assert freight.capabilities is not None
    assert freight.capabilities.physical is CapabilitySupport.SERVICE
    assert freight.capabilities.quality is CapabilitySupport.CONTRACTUAL

    concentrates = DEFAULT_MARKET_PROFILE_REGISTRY.get("TEMPLATE.METALS.CONCENTRATES")
    assert concentrates.settlement_convention is not None
    assert concentrates.settlement_convention.allow_provisional is True


def test_registry_derivation_user_override_and_exports():
    reg = MarketProfileRegistry([energy.natural_gas_profile()])
    custom = reg.derive(
        "TEMPLATE.ENERGY.NATURAL_GAS",
        profile_id="USER.TTF.PHYSICAL",
        register=True,
        trading_calendar_id="ICE_ENDEX",
        delivery_calendar_id="TTF_GAS_DAY",
        settlement_calendar_id="TARGET2",
    )
    assert reg.get("USER.TTF.PHYSICAL") == custom
    assert custom.trading_calendar_id == "ICE_ENDEX"
    assert custom.settlement_calendar_id == "TARGET2"

    with pytest.raises(ValueError):
        reg.register(custom)
    with pytest.raises(KeyError):
        reg.get("NONEXISTENT.PROFILE")

    # Verify all sector subpackages and public symbols
    for pkg in (market_profiles, energy, metals, agriculture, environmental, other):
        for symbol in pkg.__all__:
            assert hasattr(pkg, symbol)
