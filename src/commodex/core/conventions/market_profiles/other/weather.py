"""Thin market convention profile template for weather derivatives."""

from __future__ import annotations

from typing import Any

from ...payment.enums import PaymentLagUnit, PaymentTermType
from ...pricing.enums import PricingMethod
from ...quotation.enums import QuotationPreset
from ...settlement.enums import SettlementMethod
from ..base import (
    CapabilitySupport,
    CommodityCapabilityProfile,
    MarketConventionProfile,
    MarketSector,
    compose_market_profile,
)

__all__ = ["CAPABILITIES", "weather_profile"]

CAPABILITIES = CommodityCapabilityProfile(
    physical=CapabilitySupport.NOT_APPLICABLE,
    cash=CapabilitySupport.SUPPORTED,
    flow_count=CapabilitySupport.OBSERVATION,
    quality=CapabilitySupport.NOT_APPLICABLE,
    benchmark_pricing=CapabilitySupport.SUPPORTED,
)


def weather_profile(
    profile_id: str = "TEMPLATE.OTHER.WEATHER",
    *,
    commodity_id: str = "WEATHER",
    **overrides: Any,
) -> MarketConventionProfile:
    """Build a thin compositional convention profile template for weather contracts."""
    return compose_market_profile(
        profile_id=profile_id,
        commodity_id=commodity_id,
        sector=MarketSector.OTHER,
        capabilities=CAPABILITIES,
        day_count_convention="ASSESSMENT_DAYS",
        quotation_preset=QuotationPreset.INDEX_POINTS,
        settlement_method=SettlementMethod.CASH,
        delivery_mechanism=None,
        quantity_unit=None,
        quality_sector=None,
        pricing_method=PricingMethod.INDEX_LINKED_PRICE,
        pricing_currency="USD",
        pricing_unit="index_point",
        payment_term=PaymentTermType.NET_N,
        payment_lag_days=5,
        payment_lag_unit=PaymentLagUnit.BUSINESS_DAYS,
        overrides=overrides or None,
    )
