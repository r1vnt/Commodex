"""Thin market convention profile template for dairy commodities."""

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

__all__ = ["CAPABILITIES", "dairy_profile"]

CAPABILITIES = CommodityCapabilityProfile(
    physical=CapabilitySupport.SUPPORTED,
    cash=CapabilitySupport.SUPPORTED,
    flow_count=CapabilitySupport.SUPPORTED,
    quality=CapabilitySupport.SUPPORTED,
    benchmark_pricing=CapabilitySupport.SUPPORTED,
)


def dairy_profile(
    profile_id: str = "TEMPLATE.AGRICULTURE.DAIRY",
    *,
    commodity_id: str = "DAIRY",
    **overrides: Any,
) -> MarketConventionProfile:
    """Build a thin compositional convention profile template for dairy products."""
    return compose_market_profile(
        profile_id=profile_id,
        commodity_id=commodity_id,
        sector=MarketSector.AGRICULTURE,
        capabilities=CAPABILITIES,
        day_count_convention="FLOW_DAYS",
        quotation_preset=QuotationPreset.USD_PER_TONNE,
        settlement_method=SettlementMethod.HYBRID,
        delivery_mechanism=PhysicalDeliveryMechanism.WAREHOUSE_RECEIPT,
        delivery_location_type=LocationType.WAREHOUSE,
        incoterm=Incoterm2020.FCA,
        quantity_unit="tonne",
        quantity_basis=QuantityBasis.NET,
        quality_sector=CommodityQualitySector.DAIRY,
        pricing_method=PricingMethod.AVERAGE_PRICE,
        pricing_currency="USD",
        pricing_unit="tonne",
        payment_term=PaymentTermType.INVOICE_DATE,
        payment_lag_days=30,
        payment_lag_unit=PaymentLagUnit.CALENDAR_DAYS,
        overrides=overrides or None,
    )
