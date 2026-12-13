"""Thin market convention profile template for water entitlements and supply."""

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

__all__ = ["CAPABILITIES", "water_profile"]

CAPABILITIES = CommodityCapabilityProfile(
    physical=CapabilitySupport.SUPPORTED,
    cash=CapabilitySupport.APPLICABLE,
    flow_count=CapabilitySupport.SUPPORTED,
    quality=CapabilitySupport.SUPPORTED,
    benchmark_pricing=CapabilitySupport.APPLICABLE,
)


def water_profile(
    profile_id: str = "TEMPLATE.OTHER.WATER",
    *,
    commodity_id: str = "WATER",
    **overrides: Any,
) -> MarketConventionProfile:
    """Build a thin compositional convention profile template for water."""
    return compose_market_profile(
        profile_id=profile_id,
        commodity_id=commodity_id,
        sector=MarketSector.OTHER,
        capabilities=CAPABILITIES,
        day_count_convention="FLOW_DAYS",
        quotation_preset=QuotationPreset.USD_PER_LOT,
        settlement_method=SettlementMethod.HYBRID,
        delivery_mechanism=PhysicalDeliveryMechanism.REGISTRY_TRANSFER,
        delivery_location_type=LocationType.REGISTRY,
        quantity_unit="acre_foot",
        quantity_basis=QuantityBasis.ACTUAL,
        quality_sector=CommodityQualitySector.WATER,
        pricing_method=PricingMethod.INDEX_LINKED_PRICE,
        pricing_currency="USD",
        pricing_unit="acre_foot",
        payment_term=PaymentTermType.INVOICE_DATE,
        payment_lag_days=15,
        payment_lag_unit=PaymentLagUnit.CALENDAR_DAYS,
        overrides=overrides or None,
    )
