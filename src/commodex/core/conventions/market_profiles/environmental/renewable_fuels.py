"""Thin market convention profile template for renewable fuels (biofuels / SAF / RINs)."""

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

__all__ = ["CAPABILITIES", "renewable_fuels_profile"]

CAPABILITIES = CommodityCapabilityProfile(
    physical=CapabilitySupport.SUPPORTED,
    cash=CapabilitySupport.SUPPORTED,
    flow_count=CapabilitySupport.OPTIONAL,
    quality=CapabilitySupport.SUPPORTED,
    benchmark_pricing=CapabilitySupport.SUPPORTED,
)


def renewable_fuels_profile(
    profile_id: str = "TEMPLATE.ENVIRONMENTAL.RENEWABLE_FUELS",
    *,
    commodity_id: str = "RENEWABLE_FUELS",
    **overrides: Any,
) -> MarketConventionProfile:
    """Build a thin compositional convention profile template for renewable fuels."""
    return compose_market_profile(
        profile_id=profile_id,
        commodity_id=commodity_id,
        sector=MarketSector.ENVIRONMENTAL,
        capabilities=CAPABILITIES,
        day_count_convention="FLOW_DAYS",
        quotation_preset=QuotationPreset.USD_PER_TONNE,
        settlement_method=SettlementMethod.HYBRID,
        delivery_mechanism=PhysicalDeliveryMechanism.TERMINAL_TRANSFER,
        delivery_location_type=LocationType.TERMINAL,
        incoterm=Incoterm2020.FOB,
        quantity_unit="tonne",
        quantity_basis=QuantityBasis.NET,
        quality_sector=CommodityQualitySector.ENVIRONMENTAL_PRODUCTS,
        pricing_method=PricingMethod.BENCHMARK_PLUS_DIFFERENTIAL,
        pricing_currency="USD",
        pricing_unit="tonne",
        payment_term=PaymentTermType.INVOICE_DATE,
        payment_lag_days=15,
        payment_lag_unit=PaymentLagUnit.CALENDAR_DAYS,
        overrides=overrides or None,
    )
