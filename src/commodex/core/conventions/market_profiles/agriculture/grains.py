"""Thin market convention profile template for grains."""

from __future__ import annotations

from typing import Any

from ...delivery.enums import Incoterm2020, LocationType
from ...payment.enums import PaymentLagUnit, PaymentTermType
from ...pricing.enums import PricingMethod
from ...quality.enums import CommodityQualitySector
from ...quantity.measurement_basis import QuantityBasis
from ...quotation.enums import QuotationPreset
from ...settlement.enums import SettlementMethod
from ...settlement.physical import PhysicalDeliveryMechanism
from ..base import (
    CapabilitySupport,
    CommodityCapabilityProfile,
    MarketConventionProfile,
    MarketSector,
    compose_market_profile,
)

__all__ = ["CAPABILITIES", "grains_profile"]

CAPABILITIES = CommodityCapabilityProfile(
    physical=CapabilitySupport.SUPPORTED,
    cash=CapabilitySupport.SUPPORTED,
    flow_count=CapabilitySupport.OPTIONAL,
    quality=CapabilitySupport.SUPPORTED,
    benchmark_pricing=CapabilitySupport.SUPPORTED,
)


def grains_profile(
    profile_id: str = "TEMPLATE.AGRICULTURE.GRAINS",
    *,
    commodity_id: str = "GRAINS",
    **overrides: Any,
) -> MarketConventionProfile:
    """Build a thin compositional convention profile template for grains."""
    return compose_market_profile(
        profile_id=profile_id,
        commodity_id=commodity_id,
        sector=MarketSector.AGRICULTURE,
        capabilities=CAPABILITIES,
        day_count_convention="ACT/365F",
        quotation_preset=QuotationPreset.US_CENTS_PER_BUSHEL,
        settlement_method=SettlementMethod.HYBRID,
        delivery_mechanism=PhysicalDeliveryMechanism.SHIPPING_CERTIFICATE,
        delivery_location_type=LocationType.PORT,
        incoterm=Incoterm2020.FOB,
        quantity_unit="bushel",
        quantity_basis=QuantityBasis.NET,
        quality_sector=CommodityQualitySector.GRAINS,
        pricing_method=PricingMethod.BENCHMARK_PLUS_DIFFERENTIAL,
        pricing_currency="USD",
        pricing_unit="bushel",
        payment_term=PaymentTermType.CASH_AGAINST_DOCUMENTS,
        payment_lag_days=5,
        payment_lag_unit=PaymentLagUnit.BUSINESS_DAYS,
        overrides=overrides or None,
    )
