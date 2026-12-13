"""Thin market convention profile template for thermal and metallurgical coal."""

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

__all__ = ["CAPABILITIES", "coal_profile"]

CAPABILITIES = CommodityCapabilityProfile(
    physical=CapabilitySupport.SUPPORTED,
    cash=CapabilitySupport.SUPPORTED,
    flow_count=CapabilitySupport.SUPPORTED,
    quality=CapabilitySupport.SUPPORTED,
    benchmark_pricing=CapabilitySupport.SUPPORTED,
)


def coal_profile(
    profile_id: str = "TEMPLATE.ENERGY.COAL",
    *,
    commodity_id: str = "COAL",
    **overrides: Any,
) -> MarketConventionProfile:
    """Build a thin compositional convention profile template for coal."""
    return compose_market_profile(
        profile_id=profile_id,
        commodity_id=commodity_id,
        sector=MarketSector.ENERGY,
        capabilities=CAPABILITIES,
        day_count_convention="FLOW_DAYS",
        quotation_preset=QuotationPreset.USD_PER_TONNE,
        settlement_method=SettlementMethod.HYBRID,
        allow_provisional_settlement=True,
        delivery_mechanism=PhysicalDeliveryMechanism.VESSEL_LOADING,
        delivery_location_type=LocationType.PORT,
        incoterm=Incoterm2020.FOB,
        quantity_unit="tonne",
        quantity_basis=QuantityBasis.NET,
        quality_sector=CommodityQualitySector.COAL,
        pricing_method=PricingMethod.BENCHMARK_PLUS_DIFFERENTIAL,
        pricing_currency="USD",
        pricing_unit="tonne",
        payment_term=PaymentTermType.LETTER_OF_CREDIT,
        payment_lag_days=15,
        payment_lag_unit=PaymentLagUnit.BUSINESS_DAYS,
        overrides=overrides or None,
    )
