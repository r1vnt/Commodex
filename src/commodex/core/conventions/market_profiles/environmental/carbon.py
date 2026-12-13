"""Thin market convention profile template for compliance carbon allowances."""

from __future__ import annotations

from typing import Any

from ...delivery.enums import LocationType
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

__all__ = ["CAPABILITIES", "carbon_allowances_profile"]

CAPABILITIES = CommodityCapabilityProfile(
    physical=CapabilitySupport.TRANSFER,
    cash=CapabilitySupport.SUPPORTED,
    flow_count=CapabilitySupport.NOT_APPLICABLE,
    quality=CapabilitySupport.ELIGIBILITY,
    benchmark_pricing=CapabilitySupport.SUPPORTED,
)


def carbon_allowances_profile(
    profile_id: str = "TEMPLATE.ENVIRONMENTAL.CARBON",
    *,
    commodity_id: str = "CARBON_ALLOWANCES",
    **overrides: Any,
) -> MarketConventionProfile:
    """Build a thin compositional convention profile template for carbon allowances."""
    return compose_market_profile(
        profile_id=profile_id,
        commodity_id=commodity_id,
        sector=MarketSector.ENVIRONMENTAL,
        capabilities=CAPABILITIES,
        day_count_convention="ACT/365F",
        quotation_preset=QuotationPreset.USD_PER_TONNE,
        settlement_method=SettlementMethod.HYBRID,
        delivery_mechanism=PhysicalDeliveryMechanism.REGISTRY_TRANSFER,
        delivery_location_type=LocationType.REGISTRY,
        quantity_unit="tCO2e",
        quantity_basis=QuantityBasis.NOMINAL,
        quality_sector=CommodityQualitySector.ENVIRONMENTAL_PRODUCTS,
        pricing_method=PricingMethod.FLOATING_PRICE,
        pricing_currency="EUR",
        pricing_unit="tCO2e",
        payment_term=PaymentTermType.NET_N,
        payment_lag_days=2,
        payment_lag_unit=PaymentLagUnit.BUSINESS_DAYS,
        overrides=overrides or None,
    )
