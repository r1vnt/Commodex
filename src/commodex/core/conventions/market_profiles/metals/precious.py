"""Thin market convention profile template for precious metals (bullion)."""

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

__all__ = ["CAPABILITIES", "precious_metals_profile"]

CAPABILITIES = CommodityCapabilityProfile(
    physical=CapabilitySupport.SUPPORTED,
    cash=CapabilitySupport.SUPPORTED,
    flow_count=CapabilitySupport.NOT_APPLICABLE,
    quality=CapabilitySupport.SUPPORTED,
    benchmark_pricing=CapabilitySupport.SUPPORTED,
)


def precious_metals_profile(
    profile_id: str = "TEMPLATE.METALS.PRECIOUS",
    *,
    commodity_id: str = "PRECIOUS_METALS",
    **overrides: Any,
) -> MarketConventionProfile:
    """Build a thin compositional convention profile template for precious metals."""
    return compose_market_profile(
        profile_id=profile_id,
        commodity_id=commodity_id,
        sector=MarketSector.METALS,
        capabilities=CAPABILITIES,
        day_count_convention="ACT/360",
        quotation_preset=QuotationPreset.USD_PER_TROY_OUNCE,
        settlement_method=SettlementMethod.HYBRID,
        delivery_mechanism=PhysicalDeliveryMechanism.VAULT_OR_ACCOUNT_TRANSFER,
        delivery_location_type=LocationType.VAULT,
        quantity_unit="troy_ounce",
        quantity_basis=QuantityBasis.NET,
        quality_sector=CommodityQualitySector.PRECIOUS_METALS,
        pricing_method=PricingMethod.FLOATING_PRICE,
        pricing_currency="USD",
        pricing_unit="troy_ounce",
        payment_term=PaymentTermType.NET_N,
        payment_lag_days=2,
        payment_lag_unit=PaymentLagUnit.BUSINESS_DAYS,
        overrides=overrides or None,
    )
