"""Thin market convention profile template for soft commodities (coffee, cocoa, sugar, cotton)."""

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

__all__ = ["CAPABILITIES", "softs_profile"]

CAPABILITIES = CommodityCapabilityProfile(
    physical=CapabilitySupport.SUPPORTED,
    cash=CapabilitySupport.SUPPORTED,
    flow_count=CapabilitySupport.NOT_APPLICABLE,
    quality=CapabilitySupport.SUPPORTED,
    benchmark_pricing=CapabilitySupport.SUPPORTED,
)


def softs_profile(
    profile_id: str = "TEMPLATE.AGRICULTURE.SOFTS",
    *,
    commodity_id: str = "SOFT_COMMODITIES",
    quality_sector: CommodityQualitySector = CommodityQualitySector.COFFEE,
    **overrides: Any,
) -> MarketConventionProfile:
    """Build a thin compositional convention profile template for soft commodities."""
    return compose_market_profile(
        profile_id=profile_id,
        commodity_id=commodity_id,
        sector=MarketSector.AGRICULTURE,
        capabilities=CAPABILITIES,
        day_count_convention="ACT/365F",
        quotation_preset=QuotationPreset.USD_PER_TONNE,
        settlement_method=SettlementMethod.HYBRID,
        delivery_mechanism=PhysicalDeliveryMechanism.WAREHOUSE_RECEIPT,
        delivery_location_type=LocationType.WAREHOUSE,
        incoterm=Incoterm2020.FOB,
        quantity_unit="tonne",
        quantity_basis=QuantityBasis.NET,
        quality_sector=quality_sector,
        pricing_method=PricingMethod.BENCHMARK_PLUS_DIFFERENTIAL,
        pricing_currency="USD",
        pricing_unit="tonne",
        payment_term=PaymentTermType.CASH_AGAINST_DOCUMENTS,
        payment_lag_days=5,
        payment_lag_unit=PaymentLagUnit.BUSINESS_DAYS,
        overrides=overrides or None,
    )
