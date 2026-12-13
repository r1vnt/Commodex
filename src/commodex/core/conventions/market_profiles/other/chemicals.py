"""Thin market convention profile template for petrochemicals and industrial chemicals."""

from __future__ import annotations

from typing import Any

from ...delivery.enums import Incoterm2020, LocationType
from ...payment.enums import PaymentLagUnit, PaymentTermType
from ...pricing.enums import PricingMethod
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

__all__ = ["CAPABILITIES", "chemicals_profile"]

CAPABILITIES = CommodityCapabilityProfile(
    physical=CapabilitySupport.SUPPORTED,
    cash=CapabilitySupport.APPLICABLE,
    flow_count=CapabilitySupport.SUPPORTED,
    quality=CapabilitySupport.SUPPORTED,
    benchmark_pricing=CapabilitySupport.SUPPORTED,
)


def chemicals_profile(
    profile_id: str = "TEMPLATE.OTHER.CHEMICALS",
    *,
    commodity_id: str = "CHEMICALS",
    **overrides: Any,
) -> MarketConventionProfile:
    """Build a thin compositional convention profile template for chemicals."""
    return compose_market_profile(
        profile_id=profile_id,
        commodity_id=commodity_id,
        sector=MarketSector.OTHER,
        capabilities=CAPABILITIES,
        day_count_convention="FLOW_DAYS",
        quotation_preset=QuotationPreset.USD_PER_TONNE,
        settlement_method=SettlementMethod.HYBRID,
        delivery_mechanism=PhysicalDeliveryMechanism.TERMINAL_TRANSFER,
        delivery_location_type=LocationType.TERMINAL,
        incoterm=Incoterm2020.FOB,
        quantity_unit="tonne",
        quantity_basis=QuantityBasis.NET,
        quality_attributes=(("purity", "%"), ("moisture", "ppm"), ("colour", "APHA")),
        pricing_method=PricingMethod.BENCHMARK_PLUS_DIFFERENTIAL,
        pricing_currency="USD",
        pricing_unit="tonne",
        payment_term=PaymentTermType.INVOICE_DATE,
        payment_lag_days=30,
        payment_lag_unit=PaymentLagUnit.CALENDAR_DAYS,
        overrides=overrides or None,
    )
