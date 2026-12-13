"""Thin market convention profile template for maritime / commodity freight."""

from __future__ import annotations

from typing import Any

from ...delivery.enums import LocationType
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

__all__ = ["CAPABILITIES", "freight_profile"]

CAPABILITIES = CommodityCapabilityProfile(
    physical=CapabilitySupport.SERVICE,
    cash=CapabilitySupport.SUPPORTED,
    flow_count=CapabilitySupport.SUPPORTED,
    quality=CapabilitySupport.CONTRACTUAL,
    benchmark_pricing=CapabilitySupport.SUPPORTED,
)


def freight_profile(
    profile_id: str = "TEMPLATE.OTHER.FREIGHT",
    *,
    commodity_id: str = "FREIGHT",
    **overrides: Any,
) -> MarketConventionProfile:
    """Build a thin compositional convention profile template for freight / FFAs."""
    return compose_market_profile(
        profile_id=profile_id,
        commodity_id=commodity_id,
        sector=MarketSector.OTHER,
        capabilities=CAPABILITIES,
        day_count_convention="FLOW_DAYS",
        quotation_preset=QuotationPreset.USD_PER_DAY,
        settlement_method=SettlementMethod.CASH,
        delivery_mechanism=PhysicalDeliveryMechanism.CUSTOM_MECHANISM,
        delivery_location_type=LocationType.PORT,
        quantity_unit="day",
        quantity_basis=QuantityBasis.NOMINAL,
        quality_attributes=(("vessel_class", "category"),),
        pricing_method=PricingMethod.AVERAGE_PRICE,
        pricing_currency="USD",
        pricing_unit="day",
        payment_term=PaymentTermType.END_OF_MONTH,
        payment_lag_days=5,
        payment_lag_unit=PaymentLagUnit.BUSINESS_DAYS,
        overrides=overrides or None,
    )
