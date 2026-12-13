"""Thin market convention profile template for renewable energy certificates (RECs / GoOs)."""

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

__all__ = ["CAPABILITIES", "renewable_certificates_profile"]

CAPABILITIES = CommodityCapabilityProfile(
    physical=CapabilitySupport.TRANSFER,
    cash=CapabilitySupport.APPLICABLE,
    flow_count=CapabilitySupport.NOT_APPLICABLE,
    quality=CapabilitySupport.ELIGIBILITY,
    benchmark_pricing=CapabilitySupport.SUPPORTED,
)


def renewable_certificates_profile(
    profile_id: str = "TEMPLATE.ENVIRONMENTAL.CERTIFICATES",
    *,
    commodity_id: str = "RENEWABLE_CERTIFICATES",
    **overrides: Any,
) -> MarketConventionProfile:
    """Build a thin compositional convention profile template for renewable certificates."""
    return compose_market_profile(
        profile_id=profile_id,
        commodity_id=commodity_id,
        sector=MarketSector.ENVIRONMENTAL,
        capabilities=CAPABILITIES,
        day_count_convention="ACT/365F",
        quotation_preset=QuotationPreset.EUR_PER_MWH,
        settlement_method=SettlementMethod.PHYSICAL,
        delivery_mechanism=PhysicalDeliveryMechanism.REGISTRY_TRANSFER,
        delivery_location_type=LocationType.REGISTRY,
        quantity_unit="MWh",
        quantity_basis=QuantityBasis.NOMINAL,
        quality_sector=CommodityQualitySector.ENVIRONMENTAL_PRODUCTS,
        pricing_method=PricingMethod.FIXED_PRICE,
        pricing_currency="EUR",
        pricing_unit="MWh",
        payment_term=PaymentTermType.INVOICE_DATE,
        payment_lag_days=5,
        payment_lag_unit=PaymentLagUnit.BUSINESS_DAYS,
        overrides=overrides or None,
    )
