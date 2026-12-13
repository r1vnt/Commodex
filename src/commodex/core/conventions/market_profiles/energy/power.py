"""Thin market convention profile template for electricity / power."""

from __future__ import annotations

from typing import Any

from ...delivery.enums import LocationType
from ...payment.enums import PaymentTermType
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

__all__ = ["CAPABILITIES", "power_profile"]

CAPABILITIES = CommodityCapabilityProfile(
    physical=CapabilitySupport.SUPPORTED,
    cash=CapabilitySupport.SUPPORTED,
    flow_count=CapabilitySupport.SUPPORTED,
    quality=CapabilitySupport.NOT_APPLICABLE,
    benchmark_pricing=CapabilitySupport.SUPPORTED,
)


def power_profile(
    profile_id: str = "TEMPLATE.ENERGY.POWER",
    *,
    commodity_id: str = "ELECTRICITY",
    **overrides: Any,
) -> MarketConventionProfile:
    """Build a thin compositional convention profile template for electricity."""
    return compose_market_profile(
        profile_id=profile_id,
        commodity_id=commodity_id,
        sector=MarketSector.ENERGY,
        capabilities=CAPABILITIES,
        day_count_convention="FLOW_HOURS",
        quotation_preset=QuotationPreset.EUR_PER_MWH,
        settlement_method=SettlementMethod.HYBRID,
        delivery_mechanism=PhysicalDeliveryMechanism.GRID_DELIVERY,
        delivery_location_type=LocationType.GRID_ZONE,
        quantity_unit="MWh",
        quantity_basis=QuantityBasis.ENERGY_EQUIVALENT,
        quality_sector=None,
        pricing_method=PricingMethod.AVERAGE_PRICE,
        pricing_currency="EUR",
        pricing_unit="MWh",
        payment_term=PaymentTermType.END_OF_MONTH,
        overrides=overrides or None,
    )
